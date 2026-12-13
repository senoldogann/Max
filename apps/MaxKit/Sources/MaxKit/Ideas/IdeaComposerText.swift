import Foundation

/// What tapping an idea puts in the chat composer: the title, then the why on
/// its own line when it adds something. Pure. The owner edits it and sends it;
/// nothing is sent for them.
public func ideaComposerText(_ idea: Idea) -> String {
    let title = idea.title.trimmingCharacters(in: .whitespacesAndNewlines)
    let why = idea.why.trimmingCharacters(in: .whitespacesAndNewlines)
    if why.isEmpty || why.caseInsensitiveCompare(title) == .orderedSame {
        return title
    }
    if title.isEmpty {
        return why
    }
    return title + "\n" + why
}

/// The composer's draft after `text` is put into it. Pure. An empty draft
/// (nothing but whitespace) is replaced; a draft the owner already typed is
/// kept, and `text` follows it on a new line. Empty `text` leaves the draft
/// as it was.
public func composerDraft(inserting text: String, existingDraft: String) -> String {
    let inserted = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !inserted.isEmpty else { return existingDraft }
    let typed = String(existingDraft.reversed().drop(while: \.isWhitespace).reversed())
    if typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
        return inserted
    }
    return typed + "\n" + inserted
}

/// The VoiceOver label of one idea row: the title and the why, read as one.
public func ideaAccessibilityLabel(_ row: IdeaRowModel) -> String {
    let why = row.subtitle.trimmingCharacters(in: .whitespacesAndNewlines)
    return why.isEmpty ? row.title : "\(row.title). \(why)"
}
