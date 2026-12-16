import Foundation

/// The privacy page's words and the small pure rules behind it. The copy
/// lives in its own String Catalog (`Privacy.xcstrings`), like the
/// Permissions screen, so a page that talks to the owner directly never
/// borrows a settings label.

let privacyTable = "Privacy"

/// The word the owner types before an erase; the engine takes it in any case.
public let privacyConfirmationWord = "erase"

/// One sentence of the privacy page, in the caller's language. A word other
/// screens use too, such as "Cancel", passes `table: "Shared"`.
public func privacySentence(
    _ key: String.LocalizationValue, table: String = "Privacy", locale: Locale
) -> String {
    String(
        localized: LocalizedStringResource(
            key, table: table, locale: locale, bundle: .module
        )
    )
}

/// The same sentence as a resource, for a shared view that resolves the
/// words itself, such as `MaxStateView`.
public func privacyResource(_ key: String.LocalizationValue) -> LocalizedStringResource {
    LocalizedStringResource(key, table: privacyTable, bundle: .module)
}

/// Whether the typed text is the confirmation word. Trimmed and
/// case-insensitive, the same rule the engine applies, so the button
/// enables exactly when the request would be accepted.
public func privacyConfirmationMatches(_ typed: String) -> Bool {
    typed.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == privacyConfirmationWord
}

/// What the download includes and, in plain words, everything it leaves out
/// (task 744): the archive's README names the same exclusions. Attachments
/// and drawn pictures can still be saved from the chat before an erase.
public func privacyDownloadSentence(locale: Locale) -> String {
    privacySentence(
        "Download a zip file with your chats, SOUL.md and MEMORY.md, your goals and schedules, and the settings Max runs with. Attachments, saved skills, drawn pictures, ideas, browser actions and problem reports are not in it. You can still save attachments and drawn pictures from the chat before erasing.",
        locale: locale
    )
}

/// What the erase deletes, including the data the archive leaves out, so the
/// owner knows what to save separately before erasing (task 744).
public func privacyEraseSentence(locale: Locale) -> String {
    privacySentence(
        "Erase deletes your chats, memory, goals, schedules, attachments, saved skills, drawn pictures, ideas, browser actions, problem reports, Chrome history and backups, and unpairs the iPhone. The archive does not include attachments, saved skills, drawn pictures, ideas, browser actions or problem reports, so save any attachments or drawn pictures you want to keep from the chat first. Your settings and this Mac’s own connection stay, so Max can keep running.",
        locale: locale
    )
}

/// The local file name of a downloaded archive: the engine's own naming
/// scheme, so a file saved from the phone and one saved from the Mac read
/// the same. The engine also names the download; this is the name a share
/// sheet or a save panel starts with.
public func privacyArchiveFileName(at date: Date) -> String {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.timeZone = TimeZone(identifier: "UTC")
    formatter.dateFormat = "yyyyMMdd-HHmmss"
    return "max-export-\(formatter.string(from: date)).zip"
}

/// A byte count in the page's words: `0 B`, `512 B`, `12 KB`, `1.4 MB`.
/// Binary units, because the numbers are file sizes the Mac reports.
public func privacyBytesText(_ bytes: Int) -> String {
    let units = ["B", "KB", "MB", "GB"]
    guard bytes >= 1024 else { return "\(bytes) B" }
    var value = Double(bytes)
    var unit = 0
    while value >= 1024, unit < units.count - 1 {
        value /= 1024
        unit += 1
    }
    let rounded = (value * 10).rounded() / 10
    let number = rounded == rounded.rounded()
        ? String(Int(rounded)) : String(format: "%.1f", rounded)
    return "\(number) \(units[unit])"
}

/// What the privacy page does once an erase answers. A complete erase
/// finishes at once (`onErased`: the phone unpairs, the Mac clears its
/// chat cache). A partial erase warns first and finishes only after the
/// owner acknowledges the warning, because finishing dismisses the very
/// screen that names the paths that could not be removed.
public enum PrivacyEraseFollowUp: Equatable {
    case finish
    case warnThenFinish(failedPaths: [String])
}

/// The follow-up for one erase report's `failed_paths`, in report order.
public func privacyEraseFollowUp(failedPaths: [String]) -> PrivacyEraseFollowUp {
    failedPaths.isEmpty ? .finish : .warnThenFinish(failedPaths: failedPaths)
}
