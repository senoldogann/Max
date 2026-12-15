import Foundation

/// One owner-help card in the transcript: the step Max paused at, and
/// where it stands. Nothing the owner types in the live view is part
/// of this value, or of any other client state.
public struct ChatHelpRequest: Identifiable, Equatable, Sendable {
    public var id: String
    public var kind: HelpKind
    public var status: HelpStatus
    /// Anchors the card under the last message when Max asked.
    public var afterMessageID: UUID?
}

/// The transcript after Max asked for help: one card per request,
/// however often the event replays, and the live browser card shows
/// (the step is in Max's browser) so the owner can reach the page.
public func requestingHelp(
    _ request: HelpRequestedEvent, in transcript: ChatTranscript
) -> ChatTranscript {
    var next = completingReplySegment(in: transcript)
    next.browserUsedInRun = true
    next.lastLiveKind = .browser
    guard !next.helpRequests.contains(where: { $0.id == request.id }) else { return next }
    next.helpRequests.append(ChatHelpRequest(
        id: request.id, kind: request.kind, status: .pending,
        afterMessageID: next.messages.prefix(replyInsertionIndex(next)).last?.id))
    return next
}

/// The transcript after Continue, or the run ended while it waited.
/// A resolution for a card not held changes nothing.
public func resolvingHelp(
    id: String, status: HelpStatus, in transcript: ChatTranscript
) -> ChatTranscript {
    guard let index = transcript.helpRequests.firstIndex(where: { $0.id == id })
    else { return transcript }
    var next = transcript
    next.helpRequests[index].status = status
    return next
}
