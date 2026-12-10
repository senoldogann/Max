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

    private let client: MaxClient

    public init(client: MaxClient) {
        self.client = client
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
        } catch {
            failure = scheduleErrorMessage(for: error)
        }
        isLoading = false
    }

    /// Creates a schedule. Returns true when it was created and the sheet
    /// can close; maxd's refusal (its 422 detail) lands in `sheetFailure`.
    public func create(_ spec: ScheduleSpec) async -> Bool {
        sheetFailure = nil
        do {
            let created = try await client.createSchedule(spec)
            schedules.insert(created, at: 0)
            return true
        } catch {
            sheetFailure = scheduleErrorMessage(for: error)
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
