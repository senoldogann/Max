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
    public private(set) var supportsHierarchy = false
    private var changing = Set<String>()
    /// Why the last fetch failed, or nil.
    public private(set) var failure: String?
    /// Why the last toggle or delete failed, or nil; the screen shows it
    /// under its title.
    public private(set) var actionFailure: String?
    /// Why the last create or edit failed, or nil; the open sheet shows it,
    /// so the screen behind never changes because a sheet could not save.
    public private(set) var editorFailure: String?

    /// When the last fetch succeeded; a failed one leaves it, so the next
    /// appearance tries again. Not observed: no view reads it.
    @ObservationIgnored private var loadedAt: Date?
    /// Counts the changes this session has made to the list. A load
    /// carries the count from when it began; if a change landed while
    /// it was in flight, its answer is older than that change and is
    /// dropped instead of overwriting it (task 434).
    @ObservationIgnored private var changeGeneration = 0

    /// Called when a goal this session already held moved to done, so the
    /// apps can play the avatar's `goal_achieved` reaction once. The rule is
    /// the pure `goalAchievedReactions`; this is the wire to the avatar.
    @ObservationIgnored public var onGoalAchieved: (@MainActor () -> Void)?

    private let client: MaxClient

    public init(client: MaxClient) {
        self.client = client
    }

    /// The goals grouped for the screen.
    public var sections: [GoalSection] {
        goalSections(goals)
    }

    /// The failure to show as one line under the screen title: an
    /// action's, or a fetch's while goals stay on screen. A fetch that fails
    /// with nothing on screen is the full-area state instead.
    public var inlineFailure: String? {
        actionFailure ?? (goals.isEmpty ? nil : failure)
    }

    /// Loads the goals from maxd. A fresh fetch also clears an earlier
    /// action's failure. A second load while one is running is ignored.
    /// An answer older than a change made while it was in flight (a
    /// goal completed, edited, created or deleted) is dropped, and a
    /// cancelled load shows no failure.
    public func load() async {
        guard !isLoading else { return }
        isLoading = true
        failure = nil
        actionFailure = nil
        let generation = changeGeneration
        async let serverInfo = try? client.serverInfo()
        do {
            let fetched = try await client.listGoals()
            let version = await serverInfo
            guard generation == changeGeneration else {
                isLoading = false
                return
            }
            noteGoalAchievements(from: goals, to: fetched)
            goals = fetched
            supportsHierarchy = version?.goalHierarchy == true
            loadedAt = .now
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            if generation == changeGeneration {
                failure = ownerFacingErrorText(for: error)
            }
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

    func isChanging(_ goal: Goal) -> Bool { changing.contains(goal.id) }

    /// Completion and reopening use the current row, not a row held by an open menu.
    public func toggle(_ goal: Goal) async {
        guard let current = goals.first(where: { $0.id == goal.id }) else { return }
        await patchAction(
            current, GoalPatch(title: nil, category: nil, status: goalToggleStatus(current), progressNote: nil)
        )
    }

    func detach(_ goal: Goal) async {
        guard supportsHierarchy else { return }
        await patchAction(
            goal, GoalPatch(title: nil, category: nil, status: nil, progressNote: nil, detachFromParent: true)
        )
    }

    private func patchAction(_ goal: Goal, _ patch: GoalPatch) async {
        guard changing.insert(goal.id).inserted else { return }
        defer { changing.remove(goal.id) }
        actionFailure = nil
        do {
            let before = goals
            replace(try await client.updateGoal(id: goal.id, patch))
            noteGoalAchievements(from: before, to: goals)
        } catch {
            actionFailure = ownerFacingErrorText(for: error)
        }
    }

    /// Forgets the last create or edit failure, so a sheet opens clean.
    public func clearEditorFailure() {
        editorFailure = nil
    }

    /// Creates a goal. Returns true when it was created and the sheet can close.
    public func create(
        title: String, category: String, tracking: Bool, parentID: String? = nil
    ) async -> Bool {
        editorFailure = nil
        guard let spec = goalCreateSpec(
            title: title, category: category, tracking: tracking,
            parentID: parentID, supportsHierarchy: supportsHierarchy
        ) else {
            editorFailure = String(localized: "Max on the Mac does not support subgoals.", table: "Goals", bundle: .module)
            return false
        }
        do {
            let created = try await client.createGoal(spec)
            changeGeneration += 1
            goals.insert(created, at: 0)
            return true
        } catch {
            editorFailure = ownerFacingErrorText(for: error)
            return false
        }
    }

    /// Edits a goal's title, category and tracking through `updateGoal`.
    /// `opened` is the goal as the sheet opened it; only the fields the
    /// owner changed are sent, checked against maxd's current goal, so a
    /// stale sheet never undoes a newer change from another device (task 741).
    /// Returns true when it was saved and the sheet can close.
    public func edit(
        _ opened: Goal, title: String, category: String, tracking: Bool
    ) async -> Bool {
        editorFailure = nil
        do {
            let before = goals
            guard let current = try await client.listGoals().first(where: { $0.id == opened.id }) else {
                editorFailure = goalChangedElsewhere
                return false
            }
            switch goalEditOutcome(opened: opened, current: current, title: title, category: category, tracking: tracking) {
            case .unchanged:
                replace(current)
            case .patch(let patch):
                replace(try await client.updateGoal(id: opened.id, patch))
            case .conflict:
                replace(current)
                editorFailure = goalChangedElsewhere
                return false
            }
            noteGoalAchievements(from: before, to: goals)
            return true
        } catch {
            editorFailure = ownerFacingErrorText(for: error)
            return false
        }
    }

    /// Deletes a goal through `deleteGoal`. Returns true when it was deleted.
    /// A goal linked to a subgoal or schedule cannot be deleted.
    public func delete(_ goal: Goal) async -> Bool {
        actionFailure = nil
        do {
            try await client.deleteGoal(id: goal.id)
            changeGeneration += 1
            goals.removeAll { $0.id == goal.id }
            return true
        } catch MaxClientError.http(let statusCode, _) where statusCode == 409 {
            actionFailure = String(
                localized: "Detach or remove any subgoals and unlink any schedules before deleting this goal.", table: "Goals",
                bundle: .module
            )
            return false
        } catch {
            actionFailure = ownerFacingErrorText(for: error)
            return false
        }
    }

    private var goalChangedElsewhere: String {
        String(localized: "This goal changed on another device. Close and try again.", table: "Goals", bundle: .module)
    }

    /// Plays the one-shot reaction once for a goal that moved to done here.
    private func noteGoalAchievements(from old: [Goal], to new: [Goal]) {
        if !goalAchievedReactions(from: old, to: new).isEmpty {
            onGoalAchieved?()
        }
    }

    private func replace(_ updated: Goal) {
        changeGeneration += 1
        guard let index = goals.firstIndex(where: { $0.id == updated.id }) else { return }
        goals[index] = updated
    }
}
