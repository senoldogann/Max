import Foundation

/// The transcript after the chat is cut back to one message and a new run answers it.
///
/// Editing replaces the owner's text; asking again keeps it. The message the
/// menu named is the cut point, exactly as maxd cuts it: an owner message stays
/// and everything after it goes, a reply goes with everything after it and the
/// owner turn it answered stays. Approval cards belong to the cut turns, so the
/// ones anchored above the cut stay and the rest go. The kept owner message
/// carries the new run, and `followQueuedReplies()` streams its reply into the
/// same transcript.
public func revising(
    _ transcript: ChatTranscript, id: UUID, text: String?, runID: String
) -> ChatTranscript {
    guard let index = transcript.messages.firstIndex(where: { $0.id == id }) else {
        return transcript
    }
    let target = transcript.messages[index]
    var next = transcript
    next.messages = Array(transcript.messages.prefix(target.role.isOwner ? index + 1 : index))
    guard let owner = next.messages.lastIndex(where: { $0.role.isOwner }) else {
        return transcript
    }
    let ownerText = next.messages[owner].text
    var ownerMessage = ChatMessage(
        id: next.messages[owner].id,
        role: .owner,
        // Asked again, the turn keeps its words; edited, it takes the new ones.
        text: target.role.isOwner ? (text ?? ownerText) : ownerText,
        date: next.messages[owner].date,
        failure: nil
    )
    ownerMessage.runID = runID
    ownerMessage.runState = .running
    next.messages[owner] = ownerMessage
    next.approvals = transcript.approvals.filter { approval in
        guard let anchor = approval.afterMessageID else { return false }
        return next.messages.contains { $0.id == anchor }
    }
    next.activeToolName = nil
    next.browserUsedInRun = false
    next.browserHost = nil
    next.desktopUsedInRun = false
    next.lastLiveKind = nil
    next.streamedTextLength = 0
    next.pendingReactions = []
    return followingReply(for: ownerMessage.id, in: next)
}
