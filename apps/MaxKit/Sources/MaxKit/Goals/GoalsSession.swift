import Foundation
import Observation

/// The Goals screen's goals: loads, creates, edits and deletes them, and toggles them done.
///
/// A thin adapter over `MaxClient`: the grouping into sections is the pure
/// `goalSections` function.
@MainActor
@Observable
public final class GoalsSession {
    public private(set) var goals: [Goal] = []
    public private(set) var isLoading = false
    public private(set) var failure: String?

    private let client: MaxClient

    public init(client: MaxClient) {
        self.client = client
    }

    /// The goals grouped for the screen.
    public var sections: [GoalSection] {
        goalSections(goals)
    }

    /// Loads the goals from maxd. A second load while one is running is ignored.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        do {
            goals = try await client.listGoals()
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isLoading = false
    }

    /// Flips a goal between done and active through `updateGoal`.
    public func toggle(_ goal: Goal) async {
        let next: GoalStatus = goal.status == .done ? .active : .done
        do {
            replace(try await client.updateGoal(id: goal.id, GoalPatch(title: nil, category: nil, status: next, progressNote: nil)))
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
    }

    /// Creates a goal. Returns true when it was created and the sheet can close.
    public func create(title: String, category: String, tracking: Bool) async -> Bool {
        let spec = GoalSpec(
            title: title,
            category: category,
            status: tracking ? .tracking : .active,
            progressNote: ""
        )
        do {
            let created = try await client.createGoal(spec)
            goals.insert(created, at: 0)
            return true
        } catch {
            failure = ownerFacingErrorText(for: error)
            return false
        }
    }

    /// Edits a goal's title, category and tracking through `updateGoal`.
    /// Returns true when it was saved and the sheet can close.
    public func edit(
        _ goal: Goal, title: String, category: String, tracking: Bool
    ) async -> Bool {
        failure = nil
        let patch = GoalPatch(
            title: title,
            category: category,
            status: editedGoalStatus(current: goal.status, tracking: tracking),
            progressNote: nil
        )
        do {
            replace(try await client.updateGoal(id: goal.id, patch))
            return true
        } catch {
            failure = ownerFacingErrorText(for: error)
            return false
        }
    }

    /// Deletes a goal through `deleteGoal`. Returns true when it was deleted.
    /// A goal that still has schedules fails in maxd with 409; its message
    /// lands in `failure` for the screen's error line.
    public func delete(_ goal: Goal) async -> Bool {
        failure = nil
        do {
            try await client.deleteGoal(id: goal.id)
            goals.removeAll { $0.id == goal.id }
            return true
        } catch {
            failure = ownerFacingErrorText(for: error)
            return false
        }
    }

    private func replace(_ updated: Goal) {
        guard let index = goals.firstIndex(where: { $0.id == updated.id }) else { return }
        goals[index] = updated
    }
}
