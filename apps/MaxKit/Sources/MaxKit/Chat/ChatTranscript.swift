import Foundation

/// One approval card in the transcript: what Max asked, and where it stands.
///
/// `afterMessageID` anchors the card under the message that was last when Max
/// asked, so later replies stay below it. It is nil only when no message
/// preceded the request.
public struct ChatApproval: Identifiable, Equatable, Sendable {
    public var id: String
    public var category: ApprovalCategory
    /// What Max wants to do, as the engine worded it. Untrusted text.
    public var summary: String
    public var status: ApprovalStatus
    public var afterMessageID: UUID?
    /// A decision call for this approval is in flight.
    public var isDeciding: Bool
    /// Why the last decision call failed, shown while the card is pending.
    public var decisionError: String?

    public init(
        id: String,
        category: ApprovalCategory,
        summary: String,
        status: ApprovalStatus,
        afterMessageID: UUID?,
        isDeciding: Bool,
        decisionError: String?
    ) {
        self.id = id
        self.category = category
        self.summary = summary
        self.status = status
        self.afterMessageID = afterMessageID
        self.isDeciding = isDeciding
        self.decisionError = decisionError
    }
}

/// What the chat screen shows: the messages plus the state of the current run.
///
/// A plain value. `applying(_:to:)` folds run events into it, so the streaming logic is
/// pure and the tests cover it without a server.
public struct ChatTranscript: Equatable, Sendable {
    public var messages: [ChatMessage]
    /// The approval cards asked in this chat, in the order Max asked them.
    public var approvals: [ChatApproval]
    /// Visible, deduplicated work for the current or just finished run.
    public var activities: [ChatToolStep]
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
        approvals: [ChatApproval],
        activities: [ChatToolStep],
        streamingMessageID: UUID?,
        activeToolName: String?,
        streamedTextLength: Int,
        isRunning: Bool,
        pendingReactions: Set<AvatarReaction>,
        failure: String?
    ) {
        self.messages = messages
        self.approvals = approvals
        self.activities = activities
        self.streamingMessageID = streamingMessageID
        self.activeToolName = activeToolName
        self.streamedTextLength = streamedTextLength
        self.isRunning = isRunning
        self.pendingReactions = pendingReactions
        self.failure = failure
    }

    /// Whether Max is waiting on the owner to allow or deny an action.
    public var hasPendingApproval: Bool {
        approvals.contains { $0.status == .pending }
    }

    /// A transcript with these messages and no run.
    public static func idle(messages: [ChatMessage]) -> ChatTranscript {
        ChatTranscript(
            messages: messages,
            approvals: [],
            activities: [],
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
    next.messages.append(ChatMessage(id: UUID(), role: .owner, text: text, date: date, failure: nil))
    next.streamingMessageID = nil
    next.activeToolName = nil
    next.activities = []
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
    case .toolCall(let id, let name, let arguments):
        next = recordingToolCall(id: id, name: name, argumentsJSON: arguments, in: next)
    case .usage:
        break
    case .approvalRequested(let id, let category, let summary):
        next = requestingApproval(id: id, category: category, summary: summary, in: next)
    case .approvalResolved(let id, let status):
        next = resolvingApproval(id: id, status: status, in: next)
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

/// Keep the avatar behavior and record one visible entry per recognized call id.
private func recordingToolCall(
    id: String, name: String, argumentsJSON: String?, in transcript: ChatTranscript
) -> ChatTranscript {
    guard !transcript.activities.contains(where: { $0.id == id }) else { return transcript }
    var next = transcript
    next.activeToolName = name
    next.streamingMessageID = nil
    if let activity = toolActivity(name: name, argumentsJSON: argumentsJSON) {
        next.activities.append(ChatToolStep(id: id, activity: activity))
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

/// The caption the chat shows for a failed run.
///
/// An interrupted run stopped with the engine, which the owner cannot act on,
/// so it gets plain words. Every other failure keeps the engine's own message.
public func failureCaption(for failure: MessageFailureOut) -> String {
    switch failure.code {
    case .interrupted:
        return String(localized: "Max stopped before this reply finished.", bundle: .module)
    default:
        return failure.message
    }
}

/// The avatar's view of the transcript.
public func avatarSnapshot(of transcript: ChatTranscript, isConnected: Bool) -> AvatarSnapshot {
    AvatarSnapshot(
        isConnected: isConnected,
        isVoiceActive: false,
        isAwaitingApproval: transcript.hasPendingApproval,
        pendingReactions: transcript.pendingReactions,
        activeToolName: transcript.activeToolName,
        streamedTextLength: transcript.streamedTextLength,
        hasInteractiveRun: transcript.isRunning,
        hasScheduledRun: false
    )
}

/// The transcript after Max asked to do something risky. A request the
/// transcript already holds is not added twice, so a resumed stream that
/// replays the event leaves one card.
public func requestingApproval(
    id: String, category: ApprovalCategory, summary: String, in transcript: ChatTranscript
) -> ChatTranscript {
    guard !transcript.approvals.contains(where: { $0.id == id }) else { return transcript }
    var next = transcript
    next.approvals.append(
        ChatApproval(
            id: id,
            category: category,
            summary: summary,
            status: .pending,
            afterMessageID: transcript.messages.last?.id,
            isDeciding: false,
            decisionError: nil
        )
    )
    return next
}

/// The transcript after an approval was allowed, denied or expired.
public func resolvingApproval(
    id: String, status: ApprovalResolution, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingApproval(id: id, in: transcript) { approval in
        approval.status = ApprovalStatus(status)
        approval.isDeciding = false
        approval.decisionError = nil
    }
}

/// The transcript while the owner's decision for one approval is being sent.
public func decidingApproval(id: String, in transcript: ChatTranscript) -> ChatTranscript {
    updatingApproval(id: id, in: transcript) { approval in
        approval.isDeciding = true
        approval.decisionError = nil
    }
}

/// The transcript after maxd accepted the owner's decision.
public func decidedApproval(
    _ decided: Approval, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingApproval(id: decided.id, in: transcript) { approval in
        approval.status = decided.status
        approval.isDeciding = false
        approval.decisionError = nil
    }
}

/// The transcript after sending the owner's decision failed. A card that
/// already resolved through the event stream keeps its final state and
/// shows no error.
public func failingApprovalDecision(
    id: String, message: String, in transcript: ChatTranscript
) -> ChatTranscript {
    updatingApproval(id: id, in: transcript) { approval in
        approval.isDeciding = false
        if approval.status == .pending {
            approval.decisionError = message
        }
    }
}

private func updatingApproval(
    id: String, in transcript: ChatTranscript, change: (inout ChatApproval) -> Void
) -> ChatTranscript {
    guard let index = transcript.approvals.firstIndex(where: { $0.id == id }) else {
        return transcript
    }
    var next = transcript
    change(&next.approvals[index])
    return next
}

/// Streamed text extends the reply being written, or starts a new one after a tool call.
private func appendReplyText(_ text: String, at date: Date, to transcript: inout ChatTranscript) {
    if let id = transcript.streamingMessageID,
        let index = transcript.messages.lastIndex(where: { $0.id == id })
    {
        let current = transcript.messages[index]
        transcript.messages[index] = ChatMessage(
            id: id, role: .assistant, text: current.text + text, date: current.date, failure: nil
        )
        return
    }
    let id = UUID()
    transcript.messages.append(ChatMessage(id: id, role: .assistant, text: text, date: date, failure: nil))
    transcript.streamingMessageID = id
}

/// The transcript after the run stops without a reply: the messages stay,
/// including a reply streamed so far and a message that never reached maxd,
/// and the run no longer counts as running. A failure caption is the
/// caller's job: a lost engine already says so under the composer.
func endingRun(_ transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    next.isRunning = false
    next.activeToolName = nil
    next.streamingMessageID = nil
    next.streamedTextLength = 0
    return next
}
