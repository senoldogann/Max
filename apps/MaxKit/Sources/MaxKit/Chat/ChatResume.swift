import Foundation

/// The transcript after a cut-off run is resumed (task 346).
///
/// The owner message whose reply never arrived keeps its place and its
/// words; its failure caption goes, because the new run answers it now,
/// and it carries the new run so `followQueuedReplies()` streams the
/// reply under it. Nothing is cut: a resumed run stores no owner
/// message of its own, and its reply takes the failure's place.
public func resuming(
    _ transcript: ChatTranscript, messageID: UUID, runID: String, runState: ChatRunState?
) -> ChatTranscript {
    guard let index = transcript.messages.firstIndex(where: { $0.id == messageID }) else {
        return transcript
    }
    var next = transcript
    next.messages[index].failure = nil
    next.messages[index].failureSource = nil
    next.messages[index].runID = runID
    next.messages[index].runState = runState ?? .running
    next.activeToolName = nil
    next.browserUsedInRun = false
    next.browserHost = nil
    next.desktopUsedInRun = false
    next.lastLiveKind = nil
    next.streamedTextLength = 0
    next.pendingReactions = []
    return followingReply(for: messageID, in: next)
}

/// The engine's own reason from a refused resume, or nil when the error
/// carries none the owner should read.
///
/// A 409's `detail` is maxd's sentence for why this run cannot be
/// resumed — already resumed, another run active, a provider that
/// cannot resume — and the chat shows it as it stands, never a silent
/// no-op (task 346). Every other failure keeps the owner-facing words
/// for its kind, so a status code or a proxy's page never reaches the
/// screen.
public func resumeRefusalText(for error: Error) -> String? {
    guard let clientError = error as? MaxClientError,
        case .http(let statusCode, let body) = clientError, statusCode == 409
    else { return nil }
    struct Envelope: Decodable {
        let detail: String
    }
    guard let envelope = try? JSONDecoder().decode(Envelope.self, from: Data(body.utf8)),
        !envelope.detail.isEmpty
    else { return nil }
    return envelope.detail
}
