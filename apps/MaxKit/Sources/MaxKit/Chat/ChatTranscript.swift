import Foundation

/// What the chat screen shows: the messages plus the state of the current run.
///
/// A plain value. `applying(_:to:)` folds run events into it, so the streaming logic is
/// pure and the tests cover it without a server.
public struct ChatTranscript: Equatable, Sendable {
    public var messages: [ChatMessage]
    /// The reply being streamed, if a run is writing one.
    public var streamingMessageID: UUID?
    /// The tool the run is executing, as the engine names it.
    public var activeToolName: String?
    /// Characters of assistant text streamed in the current run.
    public var streamedTextLength: Int
    public var isRunning: Bool
    /// Reactions that fired and have not finished playing on the avatar.
    public var pendingReactions: Set<AvatarReaction>
    /// Why the last run failed, shown under the transcript.
    public var failure: String?

    public init(
        messages: [ChatMessage],
        streamingMessageID: UUID?,
        activeToolName: String?,
        streamedTextLength: Int,
        isRunning: Bool,
        pendingReactions: Set<AvatarReaction>,
        failure: String?
    ) {
        self.messages = messages
        self.streamingMessageID = streamingMessageID
        self.activeToolName = activeToolName
        self.streamedTextLength = streamedTextLength
        self.isRunning = isRunning
        self.pendingReactions = pendingReactions
        self.failure = failure
    }

    /// A transcript with these messages and no run.
    public static func idle(messages: [ChatMessage]) -> ChatTranscript {
        ChatTranscript(
            messages: messages,
            streamingMessageID: nil,
            activeToolName: nil,
            streamedTextLength: 0,
            isRunning: false,
            pendingReactions: [],
            failure: nil
        )
    }
}

/// The transcript after the owner sends `text`: their message is added and a run starts.
public func startingRun(with text: String, at date: Date, in transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    next.messages.append(ChatMessage(id: UUID(), role: .owner, text: text, date: date))
    next.streamingMessageID = nil
    next.activeToolName = nil
    next.streamedTextLength = 0
    next.isRunning = true
    next.failure = nil
    return next
}

/// The transcript after one run event.
public func applying(_ event: RunEvent, at date: Date, to transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    switch event {
    case .textDelta(let text):
        next.activeToolName = nil
        next.streamedTextLength += text.count
        appendReplyText(text, at: date, to: &next)
    case .toolCall(_, let name, _):
        next.activeToolName = name
        next.streamingMessageID = nil
    case .usage:
        break
    case .done:
        next = endingRun(next)
        next.pendingReactions.insert(.completed)
    case .error(_, let message):
        next = endingRun(next)
        next.failure = message
        next.pendingReactions.insert(.blocked)
    }
    return next
}

/// The transcript after the run could not be started or its stream failed.
public func failingRun(with message: String, in transcript: ChatTranscript) -> ChatTranscript {
    var next = endingRun(transcript)
    next.failure = message
    next.pendingReactions.insert(.blocked)
    return next
}

/// The caption for a reply that never arrived, or nil when every message has one.
///
/// The engine marks the owner's message when its run ended in error before a
/// reply was stored, so a restarted chat can still say why nothing came back.
public func loadingFailure(of messages: [MessageOut]) -> String? {
    for message in messages.reversed() {
        guard let failure = message.failure else { continue }
        return failureCaption(for: failure)
    }
    return nil
}

/// The caption the chat shows for a failed run.
///
/// An interrupted run stopped with the engine, which the owner cannot act on,
/// so it gets plain words. Every other failure keeps the engine's own message.
public func failureCaption(for failure: MessageFailureOut) -> String {
    switch failure.code {
    case .interrupted:
        return "Max stopped before this reply finished."
    default:
        return failure.message
    }
}

/// The avatar's view of the transcript.
public func avatarSnapshot(of transcript: ChatTranscript, isConnected: Bool) -> AvatarSnapshot {
    AvatarSnapshot(
        isConnected: isConnected,
        isVoiceActive: false,
        isAwaitingApproval: false,
        pendingReactions: transcript.pendingReactions,
        activeToolName: transcript.activeToolName,
        streamedTextLength: transcript.streamedTextLength,
        hasInteractiveRun: transcript.isRunning,
        hasScheduledRun: false
    )
}

/// Streamed text extends the reply being written, or starts a new one after a tool call.
private func appendReplyText(_ text: String, at date: Date, to transcript: inout ChatTranscript) {
    if let id = transcript.streamingMessageID,
        let index = transcript.messages.lastIndex(where: { $0.id == id })
    {
        let current = transcript.messages[index]
        transcript.messages[index] = ChatMessage(
            id: id, role: .assistant, text: current.text + text, date: current.date
        )
        return
    }
    let id = UUID()
    transcript.messages.append(ChatMessage(id: id, role: .assistant, text: text, date: date))
    transcript.streamingMessageID = id
}

private func endingRun(_ transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    next.isRunning = false
    next.activeToolName = nil
    next.streamingMessageID = nil
    next.streamedTextLength = 0
    return next
}
