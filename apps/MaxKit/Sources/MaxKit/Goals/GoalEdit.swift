import Foundation

/// What saving the edit sheet does, given the goal as the sheet opened it,
/// the goal as maxd holds it now, and the sheet's fields.
enum GoalEditOutcome: Equatable {
    /// Nothing the owner changed needs writing.
    case unchanged
    /// Send only the fields the owner changed in the sheet.
    case patch(GoalPatch)
    /// Another device changed a field the owner also changed, to something else.
    case conflict
}

/// The edit as a delta against the goal the sheet opened with.
///
/// A field the owner left alone is never sent, so a newer change made on
/// another device (a completion on the Mac while the iPhone renames) stays.
/// A field the owner changed is checked against maxd's current value: if
/// that moved since the sheet opened and differs from the owner's value,
/// the edit is a conflict and nothing is written (task 741).
func goalEditOutcome(
    opened: Goal, current: Goal, title: String, category: String, tracking: Bool
) -> GoalEditOutcome {
    let newTitle = changedField(opened: opened.title, current: current.title, draft: title)
    let newCategory = changedField(opened: opened.category, current: current.category, draft: category)
    let newStatus = changedStatus(opened: opened.status, current: current.status, tracking: tracking)
    if newTitle == .conflict || newCategory == .conflict || newStatus == .conflict {
        return .conflict
    }
    let patch = GoalPatch(
        title: newTitle.value, category: newCategory.value, status: newStatus.value, progressNote: nil
    )
    guard patch.title != nil || patch.category != nil || patch.status != nil else { return .unchanged }
    return .patch(patch)
}

/// One field's part of the delta.
private enum FieldChange<Value: Equatable>: Equatable {
    case keep
    case write(Value)
    case conflict

    var value: Value? {
        guard case .write(let value) = self else { return nil }
        return value
    }
}

private func changedField(opened: String, current: String, draft: String) -> FieldChange<String> {
    guard draft != opened, draft != current else { return .keep }
    return current == opened ? .write(draft) : .conflict
}

private func changedStatus(opened: GoalStatus, current: GoalStatus, tracking: Bool) -> FieldChange<GoalStatus> {
    guard tracking != (opened == .tracking) else { return .keep }
    let status = editedGoalStatus(current: current, tracking: tracking)
    guard status != current else { return .keep }
    return current == opened ? .write(status) : .conflict
}
