import Foundation

/// One approval card in the transcript: what Max asked, and where it stands.
///
/// `afterMessageID` anchors the card under the message that was last when Max
/// asked, so later replies stay below it. It is nil only when no message
/// preceded the request.
public struct ChatApproval: Identifiable, Equatable, Sendable {
    public var id: String
    /// The most specific category, as older engines sent it alone.
    public var category: ApprovalCategory
    /// Every category the approval covers, in the engine's catalog order.
    /// Never empty, so the card shows a row per category.
    public var categories: [ApprovalCategory]
    /// What Max wants to do, as the engine worded it. Untrusted text.
    public var summary: String
    /// The card's title kind and typed arguments, icon kind and detail
    /// rows, as the engine built them from the resolved target. Nil or
    /// empty from an older engine, which reads as the generic title.
    public var titleKey: ApprovalTitleKey?
    public var titleArgs: ApprovalTitleArgs
    public var icon: ApprovalIcon?
    public var details: [ApprovalDetail]
    public var status: ApprovalStatus
    public var afterMessageID: UUID?
    /// A decision call for this approval is in flight.
    public var isDeciding: Bool
    /// Why the last decision call failed, shown while the card is pending.
    public var decisionError: String?

    public init(
        id: String,
        category: ApprovalCategory,
        categories: [ApprovalCategory],
        summary: String,
        titleKey: ApprovalTitleKey? = nil,
        titleArgs: ApprovalTitleArgs = ApprovalTitleArgs(),
        icon: ApprovalIcon? = nil,
        details: [ApprovalDetail] = [],
        status: ApprovalStatus,
        afterMessageID: UUID?,
        isDeciding: Bool,
        decisionError: String?
    ) {
        self.id = id
        self.category = category
        self.categories = categories.isEmpty ? [category] : categories
        self.summary = summary
        self.titleKey = titleKey
        self.titleArgs = titleArgs
        self.icon = icon
        self.details = details
        self.status = status
        self.afterMessageID = afterMessageID
        self.isDeciding = isDeciding
        self.decisionError = decisionError
    }
}

/// A card in the transcript still waiting on the owner, by kind and id.
/// The waiting caption and the scroll to the card name it this way, so a
/// secret request and an approval that share an id never stand in for
/// each other.
public enum PendingChatCard: Equatable, Hashable, Sendable {
    case secret(String)
    case approval(String)
}

/// What the chat screen shows: the messages plus the state of the current run.
///
/// A plain value. `applying(_:to:)` folds run events into it, so the streaming logic is
/// pure and the tests cover it without a server.
public struct ChatTranscript: Equatable, Sendable {
    public var messages: [ChatMessage]
    /// The approval cards asked in this chat, in the order Max asked them.
    public var approvals: [ChatApproval]
    /// The secret cards asked in this chat, in the order Max asked them.
    /// The typed values are never here; see `ChatSecretRequest`.
    public var secretRequests: [ChatSecretRequest] = []
    /// The reply segment still being collected from text deltas. It stays
    /// hidden until a non-text event or the end of the run completes it,
    /// then the whole bubble pops in at once.
    public var collectingReplyID: UUID?
    /// The reply segment most recently completed, so its bubble can pop in.
    /// Nil until a segment completes in this transcript.
    public var completedReplyID: UUID?
    /// The tool the run is executing, as the engine names it.
    public var activeToolName: String?
    /// Whether this run has used the browser, so the live card shows until the reply pops in.
    public var browserUsedInRun: Bool
    /// The host of the last page this run navigated to, for the card's step words.
    /// Nil before any navigation in this run.
    public var browserHost: String?
    /// Characters of assistant text streamed in the current run.
    public var streamedTextLength: Int
    var runOwnerMessageID: UUID?
    public var isRunning: Bool
    /// Reactions that fired and have not finished playing on the avatar.
    public var pendingReactions: Set<AvatarReaction>
    /// Why the last run failed, shown under the transcript.
    public var failure: String?

    public init(
        messages: [ChatMessage],
        approvals: [ChatApproval],
        collectingReplyID: UUID?,
        completedReplyID: UUID?,
        activeToolName: String?,
        browserUsedInRun: Bool,
        browserHost: String?,
        streamedTextLength: Int,
        isRunning: Bool,
        pendingReactions: Set<AvatarReaction>,
        failure: String?
    ) {
        self.messages = messages
        self.approvals = approvals
        self.collectingReplyID = collectingReplyID
        self.completedReplyID = completedReplyID
        self.activeToolName = activeToolName
        self.browserUsedInRun = browserUsedInRun
        self.browserHost = browserHost
        self.streamedTextLength = streamedTextLength
        self.isRunning = isRunning
        self.pendingReactions = pendingReactions
        self.failure = failure
    }

    /// Whether Max is waiting on the owner to allow or deny an action.
    public var hasPendingApproval: Bool {
        approvals.contains { $0.status == .pending }
    }

    /// Whether Max is waiting on the owner to type a secret.
    public var hasPendingSecretRequest: Bool {
        secretRequests.contains { $0.status == .pending }
    }

    /// The secret card waiting on the owner, for the live viewer's banner.
    public var pendingSecretRequest: ChatSecretRequest? {
        secretRequests.first { $0.status == .pending }
    }

    /// The approval card waiting on the owner, if any.
    public var pendingApproval: ChatApproval? {
        approvals.first { $0.status == .pending }
    }

    /// The one card the waiting caption stands for: a secret request
    /// before an approval, the caption's own order. Nil when the run
    /// waits on nobody.
    public var pendingCard: PendingChatCard? {
        if let request = pendingSecretRequest { return .secret(request.id) }
        if let approval = pendingApproval { return .approval(approval.id) }
        return nil
    }

    /// A transcript with these messages and no run.
    public static func idle(messages: [ChatMessage]) -> ChatTranscript {
        ChatTranscript(
            messages: messages,
            approvals: [],
            collectingReplyID: nil,
            completedReplyID: nil,
            activeToolName: nil,
            browserUsedInRun: false,
            browserHost: nil,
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
    next.collectingReplyID = nil
    next.completedReplyID = nil
    next.activeToolName = nil
    next.browserUsedInRun = false
    next.browserHost = nil
    next.streamedTextLength = 0
    next.isRunning = true
    next.failure = nil
    return next
}

/// The transcript after one run event.
public func applying(_ event: RunEvent, at date: Date, to transcript: ChatTranscript) -> ChatTranscript {
    applying(event, at: date, to: transcript, locale: .current)
}

public func applying(
    _ event: RunEvent, at date: Date, to transcript: ChatTranscript, locale: Locale
) -> ChatTranscript {
    var next = transcript
    switch event {
    case .started:
        next = startingQueuedReply(in: next)
    case .textDelta(let text):
        next.activeToolName = nil
        next.streamedTextLength += text.count
        appendReplyText(text, at: date, to: &next)
    case .toolCall(_, let name, let argumentsJSON):
        // A tool call closes the reply segment before it; the tool itself
        // never shows in the transcript.
        next = completingReplySegment(in: next)
        next.activeToolName = name
        // Saving to SOUL.md or MEMORY.md plays the one-shot reaction, so
        // a quick write still shows even when text replaces the tool at once.
        if avatarState(forTool: name) == .memorySaving {
            next.pendingReactions.insert(.memorySaving)
        }
        // The browser card follows this run's browser use, not the tool in
        // front of the owner right now: a run that browsed keeps its card
        // while it finishes its reply, and the host stays from the last
        // navigation until the run ends.
        if isBrowserTool(bareToolName(name)) {
            next.browserUsedInRun = true
            if bareToolName(name) == "browser_navigate",
                let host = browserHost(fromArgumentsJSON: argumentsJSON)
            {
                next.browserHost = host
            }
        }
    case .usage:
        break
    case .approvalRequested(let request):
        next = requestingApproval(request, in: next)
    case .approvalResolved(let id, let status):
        next = resolvingApproval(id: id, status: status, in: next)
    case .secretRequested(let request):
        next = requestingSecret(request, in: next)
    case .secretResolved(let id, let status, _):
        next = resolvingSecret(id: id, status: status, in: next)
    case .done:
        next = endingRun(next)
        next.pendingReactions.insert(.completed)
    case .error(let code, let message, let detail):
        let ownerID = next.runOwnerMessageID
        next = endingRun(next)
        let failure = MessageFailureOut(code: code, message: message, errorDetail: detail)
        let caption = runErrorText(for: failure, locale: locale)
        if let index = next.messages.firstIndex(where: { $0.id == ownerID }) {
            next.messages[index].failure = caption
            next.messages[index].failureSource = failure
        } else {
            next.failure = caption
        }
        next.pendingReactions.insert(.blocked)
    }
    return next
}

/// The transcript after the reply segment being collected is complete: its
/// bubble may show, whole. Completing when nothing is collecting changes
/// nothing, so bookkeeping events never split a reply.
func completingReplySegment(in transcript: ChatTranscript) -> ChatTranscript {
    guard let id = transcript.collectingReplyID else { return transcript }
    var next = transcript
    next.collectingReplyID = nil
    next.completedReplyID = id
    return next
}

/// The transcript after the run could not be started or its stream failed.
public func failingRun(with message: String, in transcript: ChatTranscript) -> ChatTranscript {
    var next = endingRun(transcript)
    next.failure = message
    next.pendingReactions.insert(.blocked)
    return next
}

/// The avatar's view of the transcript.
public func avatarSnapshot(of transcript: ChatTranscript, isConnected: Bool) -> AvatarSnapshot {
    AvatarSnapshot(
        isConnected: isConnected,
        isVoiceActive: false,
        isAwaitingApproval: transcript.hasPendingApproval || transcript.hasPendingSecretRequest,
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
    _ request: ApprovalRequestedEvent, in transcript: ChatTranscript
) -> ChatTranscript {
    var next = completingReplySegment(in: transcript)
    guard !next.approvals.contains(where: { $0.id == request.id }) else { return next }
    next.approvals.append(
        ChatApproval(
            id: request.id,
            category: request.category,
            categories: request.categories,
            summary: request.summary,
            titleKey: request.titleKey,
            titleArgs: request.titleArgs,
            icon: request.icon,
            details: request.details,
            status: .pending,
            afterMessageID: next.messages.prefix(replyInsertionIndex(next)).last?.id,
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
    if let id = transcript.collectingReplyID,
        let index = transcript.messages.lastIndex(where: { $0.id == id })
    {
        let current = transcript.messages[index]
        transcript.messages[index] = ChatMessage(
            id: id, role: .assistant, text: current.text + text, date: current.date, failure: nil
        )
        return
    }
    let id = UUID()
    let index = replyInsertionIndex(transcript)
    transcript.messages.insert(
        ChatMessage(id: id, role: .assistant, text: text, date: date, failure: nil), at: index
    )
    transcript.collectingReplyID = id
}

func replyInsertionIndex(_ transcript: ChatTranscript) -> Int {
    let messages = transcript.messages
    if let owner = messages.firstIndex(where: { $0.id == transcript.runOwnerMessageID }),
       let followingOwner = messages[(owner + 1)...].firstIndex(where: { $0.role == .owner })
    {
        return followingOwner
    }
    return messages.endIndex
}

/// The transcript after the run stops without a reply: the messages stay,
/// including a reply streamed so far and a message that never reached maxd,
/// and the run no longer counts as running. A failure caption is the
/// caller's job: a lost engine already says so under the composer.
func endingRun(_ transcript: ChatTranscript) -> ChatTranscript {
    var next = completingReplySegment(in: transcript)
    if let index = next.messages.firstIndex(where: { $0.id == next.runOwnerMessageID }) {
        next.messages[index].runState = nil
    }
    next.runOwnerMessageID = nil
    next.isRunning = false
    next.activeToolName = nil
    next.browserUsedInRun = false
    next.browserHost = nil
    next.streamedTextLength = 0
    return next
}
