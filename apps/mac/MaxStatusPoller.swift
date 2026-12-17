import AppKit
import CryptoKit
import Foundation
import MaxKit
import Observation
import os

/// The app's own picture of maxd for as long as Max runs: the menu bar glyph,
/// the Dock badge and the news about work that ends or waits.
///
/// Owned by the app and started with it, because a scheduled run finishes, or
/// stops for an approval, with no chat and possibly no window open. One loop
/// reads the runs in flight, the waiting approvals and the feed together; the
/// snapshots go to the notifiers that word them, so the app polls maxd in one
/// place instead of one loop per feature. The notifiers run in their own task,
/// chained one poll after the next, so the permission question or a banner can
/// never hold the bar, the badge and the next poll (task 584: the bar stayed on
/// needs-you with the approval already denied). It connects on its own and
/// reconnects when polls keep failing, because maxd may have restarted and
/// written a new local token.
@MainActor
@Observable
final class MaxStatusPoller {
    /// What the menu bar item and its panel show, for the whole app.
    private(set) var status: MenuBarStatus = .unknown
    /// The runs in flight: the kill switch stops these.
    private(set) var runs: [ActiveRun] = []
    /// How many approvals wait for the owner: the Dock badge's number.
    private(set) var needsYou = 0
    private(set) var isStopping = false
    /// The panel's stop note: written only while the panel is open, so a
    /// stop that ends after a close and reopen still shows its result and
    /// one that ends while closed writes nothing (task 492).
    private(set) var panel = MenuBarPanelState()

    /// The panel's line about the last stop, while the panel is open.
    var resultText: String? { panel.resultText }

    private let approvals: ApprovalNotifier
    private let finishedRuns: RunNotifier
    /// Tells maxd Max is the active app, so a push that does not
    /// need the owner's answer is not sent to the phone while they
    /// are looking at Max here (task 884). Fed by every poll and by
    /// the app becoming active or resigning, so leaving Max reports
    /// background at once instead of at the next poll.
    private let presenceReporter = PresenceReporter()
    private var client: MaxClient?
    private var pollTask: Task<Void, Never>?
    /// The notifier work of the polls so far, chained so each poll's
    /// notifications run after the one before it and the loop never waits
    /// for them: the first approval of a run asks for the notification
    /// permission, and the owner may take their time to answer.
    private var notifierWork: Task<Void, Never>?
    private var failedPolls = 0
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "MaxStatusPoller")

    private static let pollInterval = Duration.seconds(5)
    /// Internal so the approval notifier knows when a page was full.
    static let approvalLimit = 30
    private static let feedLimit = 20
    /// How many failed polls in a row reread maxd's token.
    private static let failedPollsBeforeReconnect = 3

    init(approvals: ApprovalNotifier, finishedRuns: RunNotifier) {
        self.approvals = approvals
        self.finishedRuns = finishedRuns
    }

    /// Starts polling, once. Later calls are no-ops, so a second window never
    /// starts a second poller.
    func start() {
        guard pollTask == nil else { return }
        for name in [
            NSApplication.didBecomeActiveNotification,
            NSApplication.didResignActiveNotification,
        ] {
            _ = NotificationCenter.default.addObserver(
                forName: name, object: nil, queue: .main
            ) { [weak self] _ in
                MainActor.assumeIsolated { self?.reportPresence() }
            }
        }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await pollOnce()
                try? await Task.sleep(for: Self.pollInterval)
            }
        }
    }

    /// Hands the presence reporter the poller's client and whether
    /// Max is the active app (task 884).
    private func reportPresence() {
        let client = self.client
        let foreground = NSApp.isActive
        Task { await presenceReporter.update(client: client, foreground: foreground) }
    }

    /// Stops every run in flight, then reads the state again. The typed
    /// outcome is shared with the Mac rail (task 728, item 1): a missing
    /// client, a stop already running and a failed request all come
    /// back unconfirmed instead of vanishing, and the state is re-read
    /// either way so the bar and the badge never keep a stale count.
    @discardableResult
    func stopEverything() async -> StopEverythingOutcome {
        let client = connectedClient()
        switch stopEverythingAttempt(hasClient: client != nil, isStopping: isStopping) {
        case .unconfirmedAlreadyStopping:
            return .unconfirmed(
                message: String(localized: "A stop is already running.")
            )
        case .unconfirmedMissingClient:
            let outcome = StopEverythingOutcome.unconfirmed(
                message: String(
                    localized: "Max could not reach the engine, so the stop is unconfirmed."
                )
            )
            panel.beginStop()
            panel.recordStopResult(stopResultText(for: outcome))
            await pollOnce()
            return outcome
        case .send:
            break
        }
        guard let client else {
            // Unreachable: `.send` above means a client was there. The
            // guard keeps the compiler, not the owner, from seeing it.
            return .unconfirmed(
                message: String(
                    localized: "Max could not reach the engine, so the stop is unconfirmed."
                )
            )
        }
        isStopping = true
        panel.beginStop()
        let outcome: StopEverythingOutcome
        do {
            outcome = .stopped(count: try await client.stopAllRuns().count)
        } catch {
            outcome = .unconfirmed(message: localEngineErrorText(for: error))
        }
        isStopping = false
        panel.recordStopResult(stopResultText(for: outcome))
        await pollOnce()
        return outcome
    }

    /// The panel's line for an outcome; the rail words its own alert
    /// from the same outcome.
    private func stopResultText(for outcome: StopEverythingOutcome) -> String {
        switch outcome {
        case .stopped(let count):
            return count == 0
                ? String(localized: "Nothing was running.")
                : String(localized: "Stopped \(count) tasks.")
        case .unconfirmed(let message):
            return message
        }
    }

    /// The panel opened: the stop note starts empty, and a stop that ends
    /// from now on shows its result, even after a close and reopen.
    func panelOpened() {
        panel.open()
    }

    /// The panel closed: a stop that ends while closed writes nothing.
    func panelClosed() {
        panel.close()
    }

    /// One poll: publish what maxd says, and hand each part to its notifier.
    /// A failed poll marks the engine unreachable and keeps no stale count; the
    /// next poll retries, and after three in a row the client is reread.
    private func pollOnce() async {
        let ticket = approvals.notificationConnection.beginPoll()
        guard let client = connectedClient() else {
            guard approvals.notificationConnection.finishPoll(ticket) else { return }
            reportPresence()
            markUnreachable()
            return
        }
        reportPresence()
        let polled: PolledState
        do {
            polled = try await read(client)
        } catch {
            guard approvals.notificationConnection.finishPoll(ticket) else { return }
            logger.warning("status poll failed: \(error.localizedDescription, privacy: .public)")
            failedPolls += 1
            if failedPolls >= Self.failedPollsBeforeReconnect {
                self.client = nil
                failedPolls = 0
            }
            markUnreachable()
            return
        }
        guard approvals.notificationConnection.finishPoll(
            ticket, client: client, origin: polled.origin
        ) else { return }
        failedPolls = 0
        apply(polled)
    }

    /// Publishes one poll's state, then hands its approvals and feed to the
    /// notifiers without waiting for them. The state comes first and on its
    /// own: what the bar, the badge and the next poll show must not depend on
    /// a banner.
    private func apply(_ polled: PolledState) {
        let waiting = polled.approvals.count
        runs = polled.runs
        needsYou = waiting
        status = menuBarStatus(
            hasPolled: true,
            isConnected: true,
            activeRuns: polled.runs,
            needsYou: waiting
        )
        NSApp.dockTile.badgeLabel = dockBadgeLabel(needsYou: polled.waitingCount)
        // The widget snapshot rides the same poll (task 456); the
        // writer dedupes, so this writes only on a change.
        WidgetSnapshotWriter.shared.publish(
            workingCount: polled.runs.count,
            needsYouCount: polled.waitingCount,
            engineRunning: true
        )
        scheduleNotifierWork(polled)
    }

    /// Runs one poll's notifier work after the work of the polls before it. A
    /// notifier marks what it has seen before it awaits anything, so the chain
    /// still never notifies twice, and a poll that finds a new approval keeps
    /// polling while the permission question or the banner is on screen.
    private func scheduleNotifierWork(_ polled: PolledState) {
        guard let origin = polled.origin else { return }
        let previous = notifierWork
        let approvals = approvals
        let finishedRuns = finishedRuns
        notifierWork = Task {
            await previous?.value
            guard approvals.notificationConnection.client(for: origin) != nil else { return }
            await approvals.applyPolled(polled.approvals, pendingLimit: Self.approvalLimit, origin: origin)
            guard approvals.notificationConnection.client(for: origin) != nil else { return }
            await finishedRuns.applyPolled(polled.feed, origin: origin) {
                approvals.notificationConnection.client(for: origin) != nil
            }
        }
    }

    /// No answer: the bar says Max is not running and the Dock badge clears,
    /// since an unknown count must not keep a number nobody can act on.
    private func markUnreachable() {
        runs = []
        needsYou = 0
        status = menuBarStatus(
            hasPolled: true, isConnected: false, activeRuns: [], needsYou: 0
        )
        NSApp.dockTile.badgeLabel = nil
        WidgetSnapshotWriter.shared.publish(
            workingCount: 0, needsYouCount: 0, engineRunning: false
        )
    }

    /// The reads one poll makes, together: one round trip each, all needed for
    /// the bar, the badge or the banners, plus the verified owner of the two
    /// notification paths. The needs-you list feeds the Dock badge; an engine
    /// without the route falls back to the approvals count.
    private func read(_ client: MaxClient) async throws -> PolledState {
        async let runs = client.listActiveRuns()
        async let approvals = client.listApprovals(status: .pending, limit: Self.approvalLimit)
        async let feed = client.feed(limit: Self.feedLimit)
        async let origin = notificationOrigin(client)
        let listed = try? await client.needsYou(engine: client.serverInfo())
        let polledRuns = try await runs
        let polledApprovals = try await approvals
        let polledFeed = try await feed
        return PolledState(
            runs: polledRuns, approvals: polledApprovals, feed: polledFeed,
            waitingCount: listed?.count ?? polledApprovals.count,
            origin: await origin
        )
    }

    private func notificationOrigin(_ client: MaxClient) async -> String? {
        do {
            let rows = try await client.devices().filter(\.current)
            guard rows.count == 1, let row = rows.first, row.kind == .local,
                row.id > 0, !row.createdAt.isEmpty
            else {
                logger.warning("status poll could not verify one current local device")
                return nil
            }
            let directory = LocalDeviceToken.defaultDataDirectory().standardizedFileURL.resolvingSymlinksInPath()
            let test = TestEnvironment.isTestMode(ProcessInfo.processInfo.environment)
            let bytes = notificationOriginBytes(
                endpoint: client.endpoint, environment: "\(test):\(directory.path)",
                deviceID: row.id, createdAt: row.createdAt
            )
            return SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        } catch {
            logger.warning("status poll could not verify the notification client: \(error.localizedDescription, privacy: .public)")
            return nil
        }
    }

    /// The client, made from maxd's current token file when there is none.
    private func connectedClient() -> MaxClient? {
        if let client { return client }
        do {
            let connected = try MacConnection.localClient()
            client = connected
            return connected
        } catch {
            logger.warning(
                "status could not read maxd's token: \(error.localizedDescription, privacy: .public)"
            )
            return nil
        }
    }
}

/// Everything one poll answered and, when verified, the origin it answers for.
/// A poll either has all the reads or failed.
private struct PolledState: Sendable {
    let runs: [ActiveRun]
    let approvals: [Approval]
    let feed: [FeedItem]
    /// The needs-you count: the Dock badge's number.
    let waitingCount: Int
    let origin: String?
}
