import Foundation
import Observation

/// The Schedules screen's schedules and goals: loads both, creates a
/// schedule, pauses or resumes one, and deletes one.
///
/// A thin adapter over `MaxClient`: the row words are the pure
/// `scheduleSubtitle` and `scheduleGlyph` functions.
@MainActor
@Observable
public final class SchedulesSession {
    public private(set) var schedules: [Schedule] = []
    public private(set) var goals: [Goal] = []
    public private(set) var isLoading = false
    public private(set) var failure: String?
    /// The create sheet's own error, kept apart from the list's `failure`
    /// so a refused create does not stay on the list after Cancel.
    public private(set) var sheetFailure: String?

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?

    private let client: MaxClient
    /// How a Full Auto loosening signs its device proof. Live against
    /// the client and this device's key; tests replace it with a stub.
    var proofFlow: DeviceProofFlow

    public init(client: MaxClient) {
        self.client = client
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
    }

    /// Loads the schedules and the goals their rows name. A second load
    /// while one is running is ignored.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        do {
            async let loadedSchedules = client.listSchedules()
            async let loadedGoals = client.listGoals()
            schedules = try await loadedSchedules
            goals = try await loadedGoals
            loadedAt = .now
        } catch {
            failure = scheduleErrorMessage(for: error)
        }
        isLoading = false
    }

    /// Loads when the screen appears, unless the last load is younger than
    /// `screenFreshnessInterval`: switching back to the screen shows the
    /// rows already there instead of fetching and rebuilding them.
    public func loadIfStale(now: Date) async {
        guard needsReloadOnAppear(
            loadedAt: loadedAt, now: now, maxAge: screenFreshnessInterval
        ) else { return }
        await load()
    }

    /// Creates a schedule. Returns true when it was created and the sheet
    /// can close; maxd's refusal (its 422 detail) lands in `sheetFailure`.
    /// A schedule born in Full Auto is signed first (task 215), like the
    /// mode switch; Ask Risky sends no proof.
    public func create(_ spec: ScheduleSpec) async -> Bool {
        sheetFailure = nil
        do {
            let created: Schedule
            if spec.approvalMode == .fullAuto {
                created = try await proofFlow.loosening(
                    target: .newSchedule(
                        prompt: spec.prompt, cron: spec.cron, timezone: spec.timezone,
                        approvalMode: spec.approvalMode.rawValue
                    ),
                    purpose: .scheduleCreate,
                    old: "none",
                    new: spec.approvalMode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Create this schedule to run risky actions without asking",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.createSchedule(spec, proof: proof)
                    }
                )
            } else {
                created = try await client.createSchedule(spec, proof: nil)
            }
            schedules.insert(created, at: 0)
            return true
        } catch {
            sheetFailure =
                error is DeviceProofFailure
                ? looseningFailureText(for: error, locale: .current)
                : scheduleErrorMessage(for: error)
            return false
        }
    }

    /// Clears the create sheet's error when the sheet closes.
    public func clearSheetFailure() {
        sheetFailure = nil
    }

    /// Pauses or resumes a schedule through `updateSchedule`.
    public func setEnabled(_ schedule: Schedule, enabled: Bool) async {
        failure = nil
        let patch = SchedulePatch(
            goalID: nil, prompt: nil, kind: nil, cron: nil, runAt: nil,
            timezone: nil, needsDesktop: nil, approvalMode: nil,
            provider: nil, enabled: enabled
        )
        do {
            replace(try await client.updateSchedule(id: schedule.id, patch))
        } catch {
            failure = scheduleErrorMessage(for: error)
        }
    }

    /// Sets how risky actions run in one schedule. Switching from Ask
    /// Risky to Full Auto loosens it, so the change is signed first
    /// (`docs/device-proof.md` section 4): a challenge, a Face ID or
    /// Touch ID prompt with no passcode fallback, then the PATCH with
    /// the proof, retried once on a 403 `needs_device_proof`.
    /// Tightening sends no proof. A failure keeps the old mode and
    /// lands in `failure`.
    public func setApprovalMode(_ schedule: Schedule, mode: ApprovalMode) async {
        guard schedule.approvalMode != mode else { return }
        failure = nil
        do {
            let updated: Schedule
            if approvalModeIsLoosening(from: schedule.approvalMode, to: mode) {
                updated = try await proofFlow.loosening(
                    target: .schedule(id: schedule.id),
                    purpose: .scheduleMode,
                    old: schedule.approvalMode.rawValue,
                    new: mode.rawValue,
                    revision: nil,
                    reason: String(
                        localized: LocalizedStringResource(
                            "Allow this schedule to run risky actions without asking",
                            bundle: .module
                        )
                    ),
                    send: { [client] proof in
                        try await client.setScheduleApprovalMode(
                            scheduleID: schedule.id, mode: mode, proof: proof
                        )
                    }
                )
            } else {
                updated = try await client.setScheduleApprovalMode(
                    scheduleID: schedule.id, mode: mode, proof: nil
                )
            }
            replace(updated)
        } catch {
            failure = looseningFailureText(for: error, locale: .current)
        }
    }

    /// Deletes a schedule through `deleteSchedule`. Returns true when it
    /// was deleted.
    public func delete(_ schedule: Schedule) async -> Bool {
        failure = nil
        do {
            try await client.deleteSchedule(id: schedule.id)
            schedules.removeAll { $0.id == schedule.id }
            return true
        } catch {
            failure = scheduleErrorMessage(for: error)
            return false
        }
    }

    private func replace(_ updated: Schedule) {
        guard let index = schedules.firstIndex(where: { $0.id == updated.id }) else { return }
        schedules[index] = updated
    }
}
