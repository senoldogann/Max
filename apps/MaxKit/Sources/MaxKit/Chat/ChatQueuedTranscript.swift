import Foundation

func queuingOwnerMessage(
    id: UUID, text: String, at date: Date, location: TurnLocation? = nil,
    in transcript: ChatTranscript, quote: ChatReplyQuote? = nil
) -> ChatTranscript {
    var next = transcript
    var message = ChatMessage(id: id, role: .owner, text: text, date: date, failure: nil)
    message.location = location
    message.runState = .queued
    message.replyQuote = quote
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
