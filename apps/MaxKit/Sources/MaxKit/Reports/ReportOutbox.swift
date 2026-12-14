import Foundation
import os

let outboxLogger = Logger(
    subsystem: "dev.senoldogan.max", category: "ReportOutbox"
)

/// The problem-report outbox: reports on disk until the engine holds
/// them.
///
/// Each entry is `Reports/<id>.json` (the report, without the
/// screenshot), `Reports/<id>.jpg` when a screenshot is attached, and
/// `Reports/<id>.outbox.json` with the entry's state. Sending writes
/// the files first and only then PUTs with the current client, so a
/// crash or a dead engine cannot lose a report the owner wrote. The
/// actor runs one flush at a time; a flush asked for while one runs
/// is coalesced into one more pass with the newest client, which is
/// how a re-pair reaches entries waiting for it. The pass loop runs in
/// a task the outbox owns, so a caller that goes away (SwiftUI cancels
/// the `.task(id:)` of a root that changed connection) cannot cancel
/// the requests it asked for; the caller only returns once the loop,
/// including the pass it coalesced into, has finished. Flushing holds
/// while the API versions differ, because the engine would refuse the
/// call for a reason that says nothing about the report.
///
/// An entry's files are removed in one order with the report file as
/// the commit point: state, report, then screenshot. A removal that
/// fails stops the delete where it is, so the entry stays whole and
/// replays to a 200 until the report file is gone; after that the next
/// pass sweeps what is left, as it does a screenshot a crashed write
/// left behind.
///
/// The roots flush on launch and when the root connection becomes
/// usable. A retry that is backing off also schedules its own next
/// flush, so a report written while maxd was down still leaves once
/// maxd is back, without waiting for the next launch.
public actor ReportOutbox {
    let directory: URL
    let remover: any OutboxFileRemover
    /// The pass loop while it runs. It is the outbox's own task, not a
    /// caller's, so cancelling a caller leaves the requests alone.
    private var runningFlush: Task<Void, Never>?
    private var pendingFlush: PendingFlush?
    private var scheduledRetry: Task<Void, Never>?

    private struct PendingFlush {
        let client: MaxClient
        let now: Date
    }

    /// Whether a flush call waits in the loop's next pass. Tests read
    /// it to act at a known point in a running flush, not to sleep.
    var hasCoalescedPass: Bool { pendingFlush != nil }

    public init(directory: URL) {
        self.directory = directory
        remover = DiskFileRemover()
    }

    init(directory: URL, remover: any OutboxFileRemover) {
        self.directory = directory
        self.remover = remover
    }

    /// The outbox in Application Support (see `directory(inApplicationSupport:)`),
    /// or nil when the system gives the app no Application Support directory.
    public static func inApplicationSupport() -> ReportOutbox? {
        guard let support = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first else {
            return nil
        }
        return ReportOutbox(directory: directory(inApplicationSupport: support))
    }

    /// Where the outbox lives inside Application Support. The iPhone's is
    /// the app's own container, so `Reports` there is Max's alone. The Mac
    /// app is not sandboxed: its Application Support is the user's shared
    /// folder, so the outbox goes in Max's own folder, as `ReportOutbox`
    /// because maxd keeps its stored reports in `reports` there and the
    /// volume ignores case.
    public static func directory(inApplicationSupport support: URL) -> URL {
        #if os(macOS)
            support.appendingPathComponent("Max/ReportOutbox", isDirectory: true)
        #else
            support.appendingPathComponent("Reports", isDirectory: true)
        #endif
    }

    /// Queues one report and, with a client whose API version matches
    /// the engine's, tries to deliver it at once. The files are
    /// written before any network call; a write failure throws and
    /// nothing is queued. Without a client, or while the versions
    /// differ, the report simply waits for the next flush. A flush
    /// already running carries this report in its next pass, and the
    /// state is read back only after that pass, so a report the pass
    /// delivers is reported as delivered.
    public func send(
        _ report: ProblemReport,
        client: MaxClient?,
        versionsMatch: Bool,
        now: Date
    ) async throws -> ReportSendResult {
        try write(report)
        guard let client, versionsMatch else {
            return .queued(.waiting)
        }
        _ = await flush(client: client, versionsMatch: versionsMatch, now: now)
        guard let entry = loadEntries().first(where: { $0.id == report.id }) else {
            return .delivered
        }
        return .queued(entry.state)
    }

    /// Tries every entry that is due, oldest first, and returns the
    /// counts after. Holds while the API versions differ. One loop
    /// runs at a time; a call during a flush coalesces into one more
    /// pass with that call's client and waits for the loop to end, so
    /// its report has had its pass before the caller reads it back.
    public func flush(
        client: MaxClient,
        versionsMatch: Bool,
        now: Date
    ) async -> ReportOutboxCounts {
        guard versionsMatch else { return counts() }
        if let running = runningFlush {
            pendingFlush = PendingFlush(client: client, now: now)
            // The caller is not made to run the pass itself: the pass
            // belongs to the loop. Cancelling this caller must not
            // cancel it.
            await running.value
            return counts()
        }
        // Cancel the scheduled retry here, in the same actor turn that
        // starts the loop: a retry already due would otherwise reach the
        // actor before the loop's task and flush with its own clock.
        scheduledRetry?.cancel()
        scheduledRetry = nil
        let running = Task {
            await self.runFlushPasses(PendingFlush(client: client, now: now))
        }
        runningFlush = running
        await running.value
        return counts()
    }

    /// Runs the passes until the loop's newest client has had one, then
    /// schedules the next retry. It runs in the outbox's own task, so
    /// a cancelled caller leaves the requests alone and the entries
    /// waiting for them untouched.
    private func runFlushPasses(_ start: PendingFlush) async {
        var current = start
        while true {
            await flushPass(client: current.client, now: current.now)
            guard !Task.isCancelled, let pending = pendingFlush else { break }
            pendingFlush = nil
            current = pending
        }
        runningFlush = nil
        scheduleRetry(client: current.client, passNow: current.now)
    }

    /// The waiting and failed counts, read from disk.
    public func counts() -> ReportOutboxCounts {
        var waiting = 0
        var failed = 0
        for entry in loadEntries() {
            switch entry.state {
            case .waiting, .waitingForRepair, .needsMacUpdate, .storeFull:
                waiting += 1
            case .failed, .unreadable:
                failed += 1
            }
        }
        return ReportOutboxCounts(waiting: waiting, failed: failed)
    }

    /// Every queued entry, oldest first, for Settings to list.
    public func entries() -> [ReportOutboxEntrySummary] {
        loadEntries().map {
            ReportOutboxEntrySummary(
                id: $0.id, createdAt: $0.report?.createdAt, state: $0.state
            )
        }
    }

    // MARK: - One flush pass

    private func flushPass(client: MaxClient, now: Date) async {
        sweepLeftovers()
        for entry in loadEntries() {
            guard let report = entry.report, isDue(entry, now: now) else {
                continue
            }
            let outcome: ReportSendOutcome
            do {
                try await client.submitProblemReport(report)
                outcome = .http(status: 200)
            } catch let error as URLError where error.code == .cancelled {
                return
            } catch let error as MaxClientError {
                switch error {
                case .http(let status, _):
                    outcome = .http(status: status)
                case .deviceTokenRejected:
                    outcome = .http(status: 401)
                case .updateNeeded:
                    outcome = .http(status: 426)
                case .invalidURL:
                    // The request can never be built; retrying the
                    // same entry cannot change that, so it fails
                    // visibly with no HTTP status.
                    outcome = .http(status: 0)
                default:
                    outcome = .networkError
                }
            } catch {
                outcome = .networkError
            }
            apply(outboxAction(for: outcome), to: entry, now: now)
        }
    }

    /// Whether an entry is tried in this pass: failed and unreadable
    /// entries are kept visible and never resent as they stand, and a
    /// backing-off entry waits for its time. The other waiting states
    /// are tried on every flush, because the flush itself is the
    /// signal that something changed: a launch, a usable connection,
    /// a re-pair, an updated Mac.
    private func isDue(_ entry: LoadedEntry, now: Date) -> Bool {
        switch entry.state {
        case .waiting:
            return entry.nextAttemptAt.map { $0 <= now } ?? true
        case .waitingForRepair, .needsMacUpdate, .storeFull:
            return true
        case .failed, .unreadable:
            return false
        }
    }

    private func apply(_ action: ReportOutboxAction, to entry: LoadedEntry, now: Date) {
        switch action {
        case .deleteEntry:
            delete(entry.id)
        case .retryWithBackoff:
            let attempts = entry.attempts + 1
            let delay = reportRetryDelay(attempt: attempts)
            saveMeta(
                EntryMeta(
                    state: .waiting, attempts: attempts,
                    nextAttemptAt: now.addingTimeInterval(delay.timeInterval)
                ),
                for: entry.id
            )
        case .waitForRepair:
            saveMeta(
                EntryMeta(
                    state: .waitingForRepair, attempts: entry.attempts,
                    nextAttemptAt: nil
                ),
                for: entry.id
            )
        case .needsMacUpdate:
            saveMeta(
                EntryMeta(
                    state: .needsMacUpdate, attempts: entry.attempts,
                    nextAttemptAt: nil
                ),
                for: entry.id
            )
        case .storeFull:
            saveMeta(
                EntryMeta(
                    state: .storeFull, attempts: entry.attempts,
                    nextAttemptAt: nil
                ),
                for: entry.id
            )
        case .failed(let status):
            saveMeta(
                EntryMeta(
                    state: .failed(status: status), attempts: entry.attempts,
                    nextAttemptAt: nil
                ),
                for: entry.id
            )
        }
    }

    /// Schedules one flush at the earliest backing-off entry's time,
    /// with the client of the flush that just ran. An entry that came
    /// due during a long pass is flushed at once; one already due at
    /// the pass's own `now` was tried in that pass, so it is not
    /// scheduled again here.
    private func scheduleRetry(client: MaxClient, passNow: Date) {
        let due = loadEntries()
            .filter { $0.state == .waiting }
            .compactMap(\.nextAttemptAt)
            .min()
        guard let due, due > passNow else { return }
        // Measured on the pass's own clock: a caller's `now` that differs
        // from the wall clock must not make a backing-off entry due at once.
        let delay = due.timeIntervalSince(passNow)
        guard delay <= 3600 else { return }
        // Weak: a retry still sleeping must not keep a dropped outbox alive.
        scheduledRetry = Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            guard !Task.isCancelled, let self else { return }
            // Clear the handle first: `flush` cancels the scheduled
            // retry, and it must not cancel this task itself, or the
            // request it makes would be cancelled with it.
            await self.clearScheduledRetry()
            guard !Task.isCancelled else { return }
            _ = await self.flush(client: client, versionsMatch: true, now: .now)
        }
    }

    private func clearScheduledRetry() {
        scheduledRetry = nil
    }
}
