import Foundation

/// Reply text streamed into the segment being collected that the published
/// transcript does not hold yet.
///
/// The collecting segment is hidden until it completes, so a text delta
/// after the first changes nothing on screen. Holding those deltas here
/// keeps the observed transcript still while a reply streams; the text
/// joins the transcript when the run or its stream ends. A tool call
/// or a new turn drops this text instead of joining it to the next answer.
public struct ChatPendingReply: Equatable, Sendable {
    /// The text not yet in the collecting message.
    var text: String
    /// Characters of `text` not yet counted in the transcript's
    /// `streamedTextLength`.
    var uncountedLength: Int

    static let empty = ChatPendingReply(text: "", uncountedLength: 0)
}

/// The published transcript and the reply text held back after one event.
struct ChatStreamStep: Equatable, Sendable {
    var transcript: ChatTranscript
    var pending: ChatPendingReply
}

/// One run event folded into the transcript, holding back the text deltas
/// the owner cannot see yet.
///
/// A text delta for the segment already being collected stays in
/// `pending`, and the transcript comes back unchanged, except for the one
/// delta that crosses the avatar's writing threshold: that one publishes
/// the streamed length so the avatar turns to `writing`. Usage keeps the
/// held text, since it changes nothing on screen. Every other event
/// first puts the held text into the transcript, then applies as
/// `applying(_:at:to:locale:)` does, so the end result equals folding
/// every event with `applying`.
func streaming(
    _ event: RunEvent,
    at date: Date,
    into transcript: ChatTranscript,
    pending: ChatPendingReply,
    locale: Locale
) -> ChatStreamStep {
    switch event {
    case .textDelta(let text, false) where isCollectingReply(transcript):
        return holdingReplyText(text, in: transcript, pending: pending)
    case .toolCall, .textDelta(_, true):
        return ChatStreamStep(
            transcript: applying(event, at: date, to: transcript, locale: locale), pending: .empty
        )
    case .recoveryStep, .approvalRequested, .secretRequested, .stepRefused:
        return ChatStreamStep(
            transcript: applying(event, at: date, to: transcript, locale: locale), pending: pending
        )
    case .usage, .toolStep:
        // Token counts and the step account change nothing on screen
        // and complete no segment.
        return ChatStreamStep(transcript: transcript, pending: pending)
    case .started, .textDelta, .approvalResolved, .secretResolved, .helpRequested, .helpResolved,
        .done, .error:
        break
    }
    let flushed = publishingPendingReply(pending, in: transcript)
    return ChatStreamStep(
        transcript: applying(event, at: date, to: flushed, locale: locale), pending: .empty
    )
}

/// A tool starts a new candidate reply. Earlier deltas described work;
/// the tool state and cards represent that work separately.
func discardingProvisionalReply(in transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    if let id = next.collectingReplyID {
        next.messages.removeAll { $0.id == id }
    }
    next.collectingReplyID = nil
    next.interruptedReplyID = nil
    next.streamedTextLength = 0
    return next
}

/// Cards must be visible while the candidate bubble is hidden and remain
/// under the same message if that candidate is discarded.
func lastVisibleMessageBeforeReply(in transcript: ChatTranscript) -> UUID? {
    transcript.messages.prefix(replyInsertionIndex(transcript))
        .last { $0.id != transcript.collectingReplyID }?.id
}

/// The transcript with the held-back text in its collecting message and
/// the streamed length counted. Held text with no collecting message left
/// is dropped: the segment it belonged to is gone.
func publishingPendingReply(
    _ pending: ChatPendingReply, in transcript: ChatTranscript
) -> ChatTranscript {
    guard pending != .empty else { return transcript }
    var next = transcript
    next.streamedTextLength += pending.uncountedLength
    if let id = next.collectingReplyID,
        let index = next.messages.lastIndex(where: { $0.id == id })
    {
        let current = next.messages[index]
        next.messages[index] = ChatMessage(
            id: id, role: .assistant, text: current.text + pending.text, date: current.date,
            failure: nil
        )
    }
    return next
}

/// Whether a text delta would only extend a hidden reply segment: one is
/// being collected and no tool is showing.
private func isCollectingReply(_ transcript: ChatTranscript) -> Bool {
    guard let id = transcript.collectingReplyID, transcript.activeToolName == nil else {
        return false
    }
    return transcript.messages.contains { $0.id == id }
}

private func holdingReplyText(
    _ text: String, in transcript: ChatTranscript, pending: ChatPendingReply
) -> ChatStreamStep {
    let held = pending.text + text
    let uncounted = pending.uncountedLength + text.count
    let published = transcript.streamedTextLength
    guard published <= writingThreshold, published + uncounted > writingThreshold else {
        return ChatStreamStep(
            transcript: transcript, pending: ChatPendingReply(text: held, uncountedLength: uncounted)
        )
    }
    var next = transcript
    next.streamedTextLength += uncounted
    return ChatStreamStep(transcript: next, pending: ChatPendingReply(text: held, uncountedLength: 0))
}
