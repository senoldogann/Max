import Foundation

/// How the owner wants Max to address them in Turkish: the informal
/// "sen" or the formal "siz". Asked only when the app language is Turkish.
public enum OwnerAddressForm: String, CaseIterable, Identifiable, Sendable {
    case informal
    case formal

    public var id: String { rawValue }
}

/// The heading of the section that holds the owner's own notes in MEMORY.md.
public let ownerNotesHeading = "Owner"

/// The longest name the notes keep, so a pasted paragraph cannot fill MEMORY.md.
public let ownerNameLimit = 60

/// True when the app's language is Turkish. `languageCode` is the first of the
/// app's preferred localizations, such as `tr` or `en`.
public func appLanguageIsTurkish(languageCode: String) -> Bool {
    languageCode.lowercased().hasPrefix("tr")
}

/// The name as it goes into the notes: surrounding space trimmed, every run of
/// whitespace (a newline included) one space, cut to `ownerNameLimit`
/// characters. Nil when nothing is left, so an empty field saves nothing.
public func ownerNotesName(fromInput input: String) -> String? {
    let words = input.split(whereSeparator: { $0.isWhitespace || $0.isNewline })
    let collapsed = words.joined(separator: " ")
    guard !collapsed.isEmpty else { return nil }
    return String(collapsed.prefix(ownerNameLimit)).trimmingCharacters(in: .whitespaces)
}

/// The "Owner" section of MEMORY.md: a heading and one bullet per answer.
/// The text is for Max, so it is English whatever the app language; the
/// address-form bullet appears only when the owner chose one.
public func ownerNotesSection(name: String, addressForm: OwnerAddressForm?) -> String {
    var lines = [
        "## \(ownerNotesHeading)",
        "- Name: \(name). Call the owner by this name.",
    ]
    switch addressForm {
    case .informal:
        lines.append("- Address the owner with the informal “sen” when you write Turkish.")
    case .formal:
        lines.append("- Address the owner with the formal “siz” when you write Turkish.")
    case nil:
        break
    }
    return lines.joined(separator: "\n")
}

/// True when MEMORY.md already has an "Owner" heading of any level, so the
/// question is not asked again. Case does not matter.
public func memoryHasOwnerNotes(content: String) -> Bool {
    content.components(separatedBy: .newlines).contains { rawLine in
        let line = rawLine.trimmingCharacters(in: .whitespaces)
        let level = line.prefix(while: { $0 == "#" }).count
        guard (1...6).contains(level), line.dropFirst(level).first == " " else { return false }
        let title = line.dropFirst(level).trimmingCharacters(in: .whitespaces)
        return title.caseInsensitiveCompare(ownerNotesHeading) == .orderedSame
    }
}

/// MEMORY.md with the section added at the end, one blank line after what is
/// there and a closing newline. An empty file becomes just the section.
public func memoryAddingOwnerNotes(content: String, section: String) -> String {
    let existing = content.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !existing.isEmpty else { return section + "\n" }
    return existing + "\n\n" + section + "\n"
}
