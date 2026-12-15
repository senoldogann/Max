import Foundation

/// Which part of the Goals screen a section is.
public enum GoalSectionKind: Hashable, Sendable {
    case tracking
    case goals
    case done
}

/// One section of the Goals screen: its kind, title, dot color and goals.
/// The completed section has no dot; it starts collapsed behind its header.
public struct GoalSection: Equatable, Sendable, Identifiable {
    public var id: String { title }
    public var kind: GoalSectionKind
    public var title: String
    public var dot: MaxTheme.ColorToken?
    public var goals: [Goal]
    public var depths: [String: Int]

    public init(
        kind: GoalSectionKind, title: String, dot: MaxTheme.ColorToken?, goals: [Goal],
        depths: [String: Int] = [:]
    ) {
        self.kind = kind
        self.title = title
        self.dot = dot
        self.goals = goals
        self.depths = depths
    }
}

private struct GoalTreeRow {
    let goal: Goal
    let depth: Int
}

/// Walk parents before descendants, preserving server order among roots and siblings.
/// Invalid cached or future rows stay visible as roots instead of disappearing.
private func goalBranches(_ goals: [Goal]) -> [[GoalTreeRow]] {
    let ids = Set(goals.map(\.id))
    var roots: [Goal] = []
    var children: [String: [Goal]] = [:]
    for goal in goals {
        if let parent = goal.parentID, parent != goal.id, ids.contains(parent) {
            children[parent, default: []].append(goal)
        } else {
            roots.append(goal)
        }
    }

    var visited = Set<String>()
    var branches: [[GoalTreeRow]] = []
    for goal in roots + goals where !visited.contains(goal.id) {
        var stack = [GoalTreeRow(goal: goal, depth: 0)]
        var branch: [GoalTreeRow] = []
        while let row = stack.popLast() {
            guard visited.insert(row.goal.id).inserted else { continue }
            branch.append(row)
            stack.append(contentsOf: (children[row.goal.id] ?? []).reversed().map {
                GoalTreeRow(goal: $0, depth: row.depth + 1)
            })
        }
        branches.append(branch)
    }
    return branches
}

private func goalBranchSection(_ branch: [GoalTreeRow]) -> GoalSectionKind {
    guard let root = branch.first?.goal else { return .goals }
    switch root.status {
    case .tracking: return .tracking
    case .active, .unknown: return .goals
    case .done:
        // A collapsed Completed tree must not hide unfinished work.
        if branch.allSatisfy({ $0.goal.status == .done }) { return .done }
        return root.previousStatus == .tracking ? .tracking : .goals
    }
}

/// Keep each family together; a branch collapses into Completed only when it is all done.
public func goalSections(_ goals: [Goal]) -> [GoalSection] {
    var groups: [GoalSectionKind: [GoalTreeRow]] = [:]
    for branch in goalBranches(goals) {
        groups[goalBranchSection(branch), default: []].append(contentsOf: branch)
    }
    let sections: [GoalSection] = [
        goalSection(.tracking, title: localized("Tracking", table: "Goals"), dot: .statusGreen, rows: groups[.tracking]),
        goalSection(.goals, title: localized("Goals", table: "Shared"), dot: .statusBlue, rows: groups[.goals]),
        goalSection(.done, title: localized("Completed", table: "Goals"), dot: nil, rows: groups[.done]),
    ]
    return sections.filter { $0.kind == .tracking || !$0.goals.isEmpty }
}

private func goalSection(
    _ kind: GoalSectionKind, title: LocalizedStringResource, dot: MaxTheme.ColorToken?,
    rows: [GoalTreeRow]?
) -> GoalSection {
    let rows = rows ?? []
    return GoalSection(
        kind: kind, title: String(localized: title), dot: dot, goals: rows.map(\.goal),
        depths: Dictionary(uniqueKeysWithValues: rows.map { ($0.goal.id, $0.depth) })
    )
}

func goalToggleStatus(_ goal: Goal) -> GoalStatus {
    guard goal.status == .done else { return .done }
    return goal.previousStatus == .tracking ? .tracking : .active
}

func goalCreateSpec(
    title: String, category: String, tracking: Bool, parentID: String?, supportsHierarchy: Bool
) -> GoalSpec? {
    guard parentID == nil || supportsHierarchy else { return nil }
    return GoalSpec(
        title: title, category: category, status: tracking ? .tracking : .active,
        progressNote: "", parentID: parentID
    )
}

func goalDiscussionDraft(_ goal: Goal) -> String {
    let topic = String(localized: "Let’s discuss my goal: \(goal.title)", table: "Goals", bundle: .module)
    guard !goal.progressNote.isEmpty else { return topic }
    let progress = String(localized: "Progress: \(goal.progressNote)", table: "Goals", bundle: .module)
    return "\(topic)\n\(progress)"
}

/// The status an edit saves: tracking on means `tracking`; tracking off
/// returns a tracked goal to `active` and leaves `active` and `done` as they are.
public func editedGoalStatus(current: GoalStatus, tracking: Bool) -> GoalStatus {
    if tracking { return .tracking }
    return current == .tracking ? .active : current
}
