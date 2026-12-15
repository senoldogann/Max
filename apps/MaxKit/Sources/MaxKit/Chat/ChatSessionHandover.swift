import Foundation

/// What a chat session hands to the session a root replaces it with, as
/// `ChatSession.handover()` decides it: the draft, the notice not shown
/// yet, the chat that was open, whether the owner was on a new
/// conversation, which recovered entries the draft holds and which it
/// already acknowledged, and the chats this device is deleting.
public struct ChatSessionHandover: Equatable, Sendable {
    public let draft: String
    public let draftIsDictated: Bool
    public let notice: ChatSessionNotice?
    /// The chat on screen, or nil when there was none: a new chat, or a
    /// session that never started. The new session's start opens it, so a
    /// return to maxd never moves an owner reading an older chat to the
    /// newest one. A send discarded after it created its chat leaves that
    /// chat here, so the carried draft goes into it (task 379).
    public let openConversationID: String?
    public let isOnNewConversation: Bool
    let draftRecoveredIDs: Set<UUID>
    let acknowledgedRecoveredIDs: Set<UUID>
    let conversationsDeletedHere: Set<String>
    /// The composer's attachment chips and the bytes behind them,
    /// with the conversation they belong to: the replacing session
    /// adopts them when it lands on that conversation, so a
    /// reconnect never loses a picked file (task 574).
    let pendingAttachments: [PendingAttachment]
    let attachmentWork: [UUID: AttachmentWork]
    let attachmentConversationID: String?
}

extension ChatSession {

    /// What this session hands to the session replacing it. The one place
    /// that decides it; both roots call it, then `prepare(replacing:)`
    /// before the new session starts and `finish(replacing:)` after.
    public func handover() -> ChatSessionHandover {
        ChatSessionHandover(
            draft: draft, draftIsDictated: draftIsDictated, notice: notice,
            openConversationID: conversationID,
            isOnNewConversation: conversationID == nil && landedOnNewConversation,
            draftRecoveredIDs: draftRecoveredIDs, acknowledgedRecoveredIDs: acknowledgedRecoveredIDs,
            conversationsDeletedHere: conversationsDeletedHere,
            pendingAttachments: pendingAttachments, attachmentWork: attachmentWork,
            attachmentConversationID: attachmentConversationID
        )
    }

    /// Before this session's start: an owner who was on a new chat stays
    /// on one, so the start never opens the newest chat first; the entries
    /// the old draft holds are not recovered a second time, nor
    /// acknowledged before `finish(replacing:)` shows their text; and the
    /// chats this device is deleting stay marked.
    public func prepare(replacing handover: ChatSessionHandover) {
        preparedHandover = handover
        startsOnNewConversation = handover.isOnNewConversation
        carriedConversationID = handover.openConversationID
        handedOverRecoveredIDs = handover.draftRecoveredIDs
        conversationsDeletedHere.formUnion(handover.conversationsDeletedHere)
    }

    /// The chat the replaced session had open, once: the next start opens
    /// it instead of the newest one. Nil for a session nothing handed one
    /// to, and after a start has taken it.
    func takeCarriedConversationID() -> String? {
        defer { carriedConversationID = nil }
        return carriedConversationID
    }

    /// After this session's start, with what the replaced session hands
    /// over now: on the Mac it stayed on screen during the start, so this
    /// can differ from what `prepare(replacing:)` was given.
    ///
    /// - The chats it began deleting meanwhile stay marked.
    /// - A new chat it went to meanwhile, pressed or landed on, is where
    ///   this session goes too.
    /// - The old draft comes first, then any text this start recovered
    ///   itself, without the entries the old session also recovered: both
    ///   sessions may have seen the same 404 for them. Those its draft
    ///   still holds are in it.
    /// - Every entry the owner sent or cleared there meanwhile leaves this
    ///   session's queue and journal, even one this session has not
    ///   recovered, and so does the queued bubble this start drew for it:
    ///   nothing here will send or follow it. A post task that picked it
    ///   and has not run yet sends nothing. A post of it already sent finds
    ///   nothing to recover when it gets a 404, saves and offers nothing
    ///   when it fails another way, and when maxd accepts it, it removes no
    ///   other entry; it then reloads the chat, so the accepted message
    ///   comes back with its run and its reply is followed. A text a failed
    ///   post of it put back in the composer leaves with `retryPost`, so the
    ///   owner never sends that text into the deleted chat again.
    /// - The notice the old session had not shown, unless the start set
    ///   its own for text the old session did not recover.
    public func finish(replacing handover: ChatSessionHandover) {
        conversationsDeletedHere.formUnion(handover.conversationsDeletedHere)
        if handover.isOnNewConversation, preparedHandover?.isOnNewConversation != true,
            (selectingConversationID ?? conversationID) != nil {
            startNewConversation()
        }
        let alsoRecovered = draftRecoveredIDs.intersection(
            handover.draftRecoveredIDs.union(handover.acknowledgedRecoveredIDs)
        )
        // A start that recovered only what the old session recovered too
        // leaves the notice to the old session, which offered that text.
        let ownNotice = !alsoRecovered.isEmpty && alsoRecovered == draftRecoveredIDs ? nil : notice
        mergeDraft(of: handover, without: alsoRecovered)
        for id in handover.acknowledgedRecoveredIDs {
            guard let entry = posts.first(where: { $0.id == id }) else { continue }
            acknowledgePending(id)
            transcript.messages.removeAll { $0.id == id && $0.runID == nil }
            // A failed post of the entry put its text back in the composer
            // and set `retryPost`; the owner sent or cleared that entry on
            // the replaced session, so sending the text here would post it
            // into the chat maxd no longer has, under the same ID.
            guard retryPost?.id == id else { continue }
            retryPost = nil
            let remaining = draftRemoving([entry.text], from: draft)
            restoreDraft(remaining, dictated: remaining == draft ? draftIsDictated : false)
        }
        draftRecoveredIDs.subtract(handover.acknowledgedRecoveredIDs)
        draftRecoveredIDs.formUnion(handover.draftRecoveredIDs)
        handedOverRecoveredIDs = []
        notice = ownNotice ?? handover.notice
        // After any new-chat move above, so the chips are judged
        // against the conversation this session finally shows.
        adoptHandoverAttachments(handover)
    }

    /// The old draft first, then this session's own draft without the
    /// texts of `alsoRecovered`, oldest first.
    private func mergeDraft(of handover: ChatSessionHandover, without alsoRecovered: Set<UUID>) {
        let repeated = posts.filter { alsoRecovered.contains($0.id) }.sorted { $0.date < $1.date }.map(\.text)
        let startedWith = draftRemoving(repeated, from: draft)
        if !handover.draft.isEmpty || startedWith != draft {
            restoreDraft(
                startedWith.isEmpty ? handover.draft : draftAppending(startedWith, to: handover.draft),
                dictated: startedWith.isEmpty && handover.draftIsDictated
            )
        }
    }
}

/// The draft without each text, once, as `draftAppending(_:to:)` joined
/// it: the draft's whole parts between blank lines that read as the
/// text's parts, the blank line after them going with them (before them,
/// for the last part). Parts are compared without the whitespace around
/// them, and "\r\n" and "\r" end a line as "\n" does. Whether a text is
/// in the draft is whether this removes it, so the two never disagree.
func draftRemoving(_ texts: [String], from draft: String) -> String {
    texts.reduce(draft) { current, text in
        guard let range = wholePartsRange(of: text, in: current) else { return current }
        return current.replacingCharacters(in: range, with: "")
    }
}

/// Where the text's parts stand in the draft as consecutive whole parts,
/// with the blank line that joins them to the rest; nil when they do not.
private func wholePartsRange(of text: String, in draft: String) -> Range<String.Index>? {
    let wanted = partRanges(of: text).map { partKey(text[$0]) }
    let parts = partRanges(of: draft)
    guard !wanted.isEmpty, wanted.count <= parts.count else { return nil }
    let keys = parts.map { partKey(draft[$0]) }
    guard let first = (0...(parts.count - wanted.count)).first(where: {
        Array(keys[$0..<($0 + wanted.count)]) == wanted
    }) else { return nil }
    let last = first + wanted.count - 1
    let isLast = last == parts.count - 1
    let start = first == 0 ? draft.startIndex : isLast ? parts[first - 1].upperBound : parts[first].lowerBound
    return start..<(isLast ? draft.endIndex : parts[last + 1].lowerBound)
}

/// The ranges of the text's parts: runs of lines with something other
/// than whitespace, split by lines that have none.
private func partRanges(of text: String) -> [Range<String.Index>] {
    let lines = text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
    var ranges: [Range<String.Index>] = []
    var current: Range<String.Index>?
    for line in lines {
        if line.allSatisfy(\.isWhitespace) {
            if let part = current { ranges.append(part) }
            current = nil
        } else {
            current = (current?.lowerBound ?? line.startIndex)..<line.endIndex
        }
    }
    if let part = current { ranges.append(part) }
    return ranges
}

/// A part as compared: its lines joined by "\n", without the whitespace
/// around the whole.
private func partKey(_ part: Substring) -> String {
    part.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        .joined(separator: "\n")
        .trimmingCharacters(in: .whitespacesAndNewlines)
}
