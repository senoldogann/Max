import Foundation

func queuingOwnerMessage(id: UUID, text: String, at date: Date, in transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    var message = ChatMessage(id: id, role: .owner, text: text, date: date, failure: nil)
    message.runState = .queued
    next.messages.append(message)
    return next
}

func followingReply(for id: UUID, in transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    next.runOwnerMessageID = id
    next.completedReplyID = nil
    next.collectingReplyID = nil
    next.failure = nil
    guard next.messages.first(where: { $0.id == id })?.runState != .queued else { return next }
    return startingQueuedReply(in: next)
}

func startingQueuedReply(in transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    if let index = next.messages.firstIndex(where: { $0.id == next.runOwnerMessageID }) {
        next.messages[index].runState = .running
    }
    next.isRunning = true
    return next
}

/// Whether the queue may post this entry now: its phase posts on this
/// engine, and it is not recovered text the session holds.
func mayPostNow(_ post: PendingChatSend, held: Set<UUID>, queueSupported: Bool) -> Bool {
    post.phase.mayPost(queueSupported: queueSupported) && !isRecovered(post, held: held)
}

func pendingSaveError() -> String {
    String(localized: "Max couldn’t save this message. Your draft is still here.", bundle: .module)
}

/// The transcript after the reply stream dropped with the engine: nothing
/// on screen says Max is still at work (no running flag, tool, host or
/// browser card), while the half-collected reply stays hidden and the
/// owner's message keeps its run, so the reload on reconnect puts the
/// stored outcome in their place.
func losingRunStream(_ transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    next.isRunning = false
    next.activeToolName = nil
    next.browserUsedInRun = false
    next.browserHost = nil
    return next
}
