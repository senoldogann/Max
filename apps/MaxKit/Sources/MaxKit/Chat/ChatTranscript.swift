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
    public var fullText: [ApprovalFullTextRow]
    /// Whether the card offers "Allow for this run" (task 392); false
    /// from an older engine, which never offers it.
    public var scopeOffered: Bool
    public var askReason: String?
    /// The "Always allow this site" offer (task 246): the exact
    /// `scheme://host` a rule would name, nil when the card carries
    /// none or the engine is older.
    public var alwaysAllowSite: String?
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
        fullText: [ApprovalFullTextRow] = [],
        scopeOffered: Bool = false,
        askReason: String? = nil,
        alwaysAllowSite: String? = nil,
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
        self.fullText = fullText
        self.scopeOffered = scopeOffered
        self.askReason = askReason
        self.alwaysAllowSite = alwaysAllowSite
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
    case help(String)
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
    public var helpRequests: [ChatHelpRequest] = []
    var recoverySteps: [ChatRecoveryStep] = []
    /// The steps refused before any card in this chat, in the order
    /// they were refused, equal adjacent rows collapsed.
    var refusedSteps: [ChatRefusedStep] = []
    /// The reply segment still being collected from text deltas. It stays
    /// hidden until the run ends; a tool call drops the provisional text.
    public var collectingReplyID: UUID?
    /// A disconnected chat can show the unfinished candidate without making it cacheable.
    var interruptedReplyID: UUID?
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
    /// Whether this run has used the Mac's desktop, so its live card and
    /// the watch button show until the reply pops in.
    public var desktopUsedInRun: Bool = false
    /// The live picture the run used most recently, so the card, the mini
    /// player and the watch button name one picture and never flicker
    /// between the browser and the Mac as tools come and go.
    public var lastLiveKind: LiveWatchKind?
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

    /// Whether Max waits on the owner to finish a step (task 249).
    public var hasPendingHelp: Bool { helpRequests.contains { $0.status == .pending } }

    /// The help card waiting on the owner, if any.
    public var pendingHelpRequest: ChatHelpRequest? {
        helpRequests.first { $0.status == .pending }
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
        if let request = pendingHelpRequest { return .help(request.id) }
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
    next.desktopUsedInRun = false
    next.lastLiveKind = nil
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
    case .textDelta(let text, let startsTurn):
        next.activeToolName = nil
        appendReplyText(text, startsTurn: startsTurn, at: date, to: &next)
    case .toolCall(_, let name, let argumentsJSON):
        next = discardingProvisionalReply(in: next)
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
        if isDesktopTool(bareToolName(name)) {
            next.desktopUsedInRun = true
            next.lastLiveKind = .desktop
        }
        if isBrowserTool(bareToolName(name)) {
            next.browserUsedInRun = true
            next.lastLiveKind = .browser
            if bareToolName(name) == "browser_navigate",
                let host = browserHost(fromArgumentsJSON: argumentsJSON)
            {
                next.browserHost = host
            }
        }
    case .recoveryStep(let id, let channel, let failed):
        if let anchor = next.runOwnerMessageID ?? next.messages.last(where: { $0.role == .owner })?.id {
            next.recoverySteps = addingRecoveryStep(
                ChatRecoveryStep(callID: id, channel: channel, failed: failed, afterMessageID: anchor),
                to: next.recoverySteps
            )
        }
    case .usage, .toolStep:
        // Token counts and the step account change nothing on screen;
        // the tool itself already showed through its tool call.
        break
    case .approvalRequested(let request):
        next = requestingApproval(request, in: next)
    case .approvalResolved(let id, let status):
        next = resolvingApproval(id: id, status: status, in: next)
    case .secretRequested(let request):
        next = requestingSecret(request, in: next)
    case .secretResolved(let id, let status, _):
        next = resolvingSecret(id: id, status: status, in: next)
    case .helpRequested(let request):
        next = requestingHelp(request, in: next)
    case .helpResolved(let id, let status):
        next = resolvingHelp(id: id, status: status, in: next)
    case .stepRefused(let event):
        next = refusingStep(event, in: next)
    case .done:
        // If there is no final text, the stored-message reload supplies
        // the engine's fallback. Do not show a whitespace-only bubble.
        if let message = next.messages.last(where: { $0.id == next.collectingReplyID }),
           message.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        {
            next = discardingProvisionalReply(in: next)
        }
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
    next.interruptedReplyID = nil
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
        isAwaitingApproval: transcript.hasPendingApproval
            || transcript.hasPendingSecretRequest || transcript.hasPendingHelp,
        pendingReactions: transcript.pendingReactions,
        activeToolName: transcript.activeToolName,
        streamedTextLength: transcript.streamedTextLength,
        hasInteractiveRun: transcript.isRunning,
        hasScheduledRun: false
    )
}


/// A turn marker takes back the candidate's text, not its identity or its neighbors.
private func appendReplyText(
    _ delta: String, startsTurn: Bool, at date: Date, to transcript: inout ChatTranscript
) {
    // Drop exactly the journal separator, never the answer's own indentation.
    let text = startsTurn && delta.hasPrefix("\n\n") ? String(delta.dropFirst(2)) : delta
    transcript.streamedTextLength = (startsTurn ? 0 : transcript.streamedTextLength) + text.count
    if let id = transcript.collectingReplyID,
        let index = transcript.messages.lastIndex(where: { $0.id == id })
    {
        let current = transcript.messages[index]
        transcript.messages[index] = ChatMessage(
            id: id, role: .assistant, text: startsTurn ? text : current.text + text,
            date: current.date, failure: nil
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
    next.desktopUsedInRun = false
    next.lastLiveKind = nil
    next.streamedTextLength = 0
    return next
}
