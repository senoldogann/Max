import Foundation

/// The display name of a bundle id: "Safari", not "com.apple.Safari".
/// The last component, with its first letter capitalised, so a Mac app
/// the engine only knows by bundle id still reads as its name. A value
/// with no dot is already a name and comes back unchanged.
public func displayName(forBundleID bundleID: String) -> String {
    guard bundleID.contains("."),
        let last = bundleID.split(separator: ".").last, !last.isEmpty
    else { return bundleID }
    return last.prefix(1).uppercased() + last.dropFirst()
}

/// The words of one action id the engine sends on an approval detail row:
/// the closed desktop and browser sets, the memory and goal actions, and
/// the desktop default "act". An unknown id reads as the generic action,
/// never as the raw id, so a newer engine's action stays legible.
public func approvalActionLabel(_ action: String, locale: Locale) -> String {
    let key: String.LocalizationValue
    var table = "Approvals"
    switch action {
    case "click": key = "Click"
    case "type": key = "Type"
    case "press": key = "Press a key"
    case "scroll": key = "Scroll"
    case "focus": key = "Focus"
    case "select": key = "Select"
    case "wait_for": key = "Wait"
    case "click_at": key = "Click at a point"
    case "drag_at": key = "Drag"
    case "memory_append": key = "Append to memory"
    case "memory_write": key = "Rewrite memory"
    case "memory_recall": key = "Read memory"
    case "goal_list": key = "Read goals"
    case "goal_create": key = "Create a goal"; table = "Shared"
    case "goal_update_progress": key = "Update a goal"
    case "schedule_list": key = "Read schedules"
    case "schedule_create": key = "Create a schedule"; table = "Shared"
    case "schedule_delete": key = "Delete a schedule"
    case "upload": key = "Upload a file"
    case "upload_run_file": key = "Upload a downloaded file"
    case "read": key = "Read"
    case "send": key = "Send"; table = "Shared"
    default: key = "Act"
    }
    return String(localized: LocalizedStringResource(key, table: table, locale: locale, bundle: .module))
}
