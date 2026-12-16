import Foundation

/// Every visible item has its own identity in the lazy chat stack.
/// A collecting reply has no row during a live run. It appears when the
/// segment completes, or as an unfinished answer after a connection loss.
enum ChatTimelineRow: Identifiable, Equatable {
    enum ID: Hashable {
        case message(UUID)
        case approval(String)
        case secret(String)
        case help(String)
        case recoveryStep(String)
        case refusedStep(UUID)
        /// The items under the last message share the scroll targets'
        /// identity type, so the scroll position can anchor on any of them.
        case typingIndicator
        case runFailure
        case liveBrowserCard
        case liveDesktopCard
    }

    case message(ChatMessage)
    case approval(ChatApproval)
    case secret(ChatSecretRequest)
    case help(ChatHelpRequest)
    case recoveryStep(ChatRecoveryStep)
    case refusedStep(ChatRefusedStep)

    var id: ID {
        switch self {
        case .message(let message): .message(message.id)
        case .approval(let approval): .approval(approval.id)
        case .secret(let request): .secret(request.id)
        case .help(let request): .help(request.id)
        case .recoveryStep(let step): .recoveryStep(step.id)
        case .refusedStep(let step): .refusedStep(step.id)
        }
    }
}

func chatTimelineRows(_ transcript: ChatTranscript) -> [ChatTimelineRow] {
    // An allowed approval folds away (task 718): the step itself
    // still shows in the tool steps and Activity, so the chat keeps
    // no card for it. Denied and expired approvals stay as one
    // muted line, so the owner sees why Max stopped.
    let approvals = Dictionary(
        grouping: transcript.approvals.filter { $0.status != .allowed },
        by: \.afterMessageID
    )
    let secrets = Dictionary(grouping: transcript.secretRequests, by: \.afterMessageID)
    let helps = Dictionary(grouping: transcript.helpRequests, by: \.afterMessageID)
    let steps = Dictionary(grouping: transcript.recoverySteps, by: \.afterMessageID)
    let refused = Dictionary(grouping: transcript.refusedSteps, by: \.afterMessageID)
    var rows = refused[nil, default: []].map(ChatTimelineRow.refusedStep)
    rows.append(contentsOf: approvals[nil, default: []].map(ChatTimelineRow.approval))
    rows.append(contentsOf: secrets[nil, default: []].map(ChatTimelineRow.secret))
    rows.append(contentsOf: helps[nil, default: []].map(ChatTimelineRow.help))

    for message in transcript.messages where isChatReplyVisible(message, in: transcript) {
        rows.append(.message(message))
        rows.append(contentsOf: steps[message.id, default: []].map(ChatTimelineRow.recoveryStep))
        rows.append(contentsOf: refused[message.id, default: []].map(ChatTimelineRow.refusedStep))
        rows.append(contentsOf: approvals[message.id, default: []].map(ChatTimelineRow.approval))
        rows.append(contentsOf: secrets[message.id, default: []].map(ChatTimelineRow.secret))
        rows.append(contentsOf: helps[message.id, default: []].map(ChatTimelineRow.help))
    }
    return rows
}

/// Live candidate text is provisional. If the connection drops, the
/// current candidate stays readable but is still excluded from the cache.
func isChatReplyVisible(_ message: ChatMessage, in transcript: ChatTranscript) -> Bool {
    message.id != transcript.collectingReplyID || message.id == transcript.interruptedReplyID
}

/// The last item the owner can see, in the order the chat stack draws
/// them: the rows, the typing dots, the run's failure, then the
/// live card. Every scroll to the bottom aims here, so a bubble that
/// pops in above the card never pushes the card off screen.
func chatScrollTarget(_ transcript: ChatTranscript) -> ChatTimelineRow.ID? {
    if showsLiveBrowserCard(transcript) { return .liveBrowserCard }
    if showsLiveDesktopCard(transcript) { return .liveDesktopCard }
    if transcript.failure != nil { return .runFailure }
    if showsChatTypingRow(transcript) { return .typingIndicator }
    return chatTimelineRows(transcript).last?.id
}

/// Whether the typing dots have their own row under the last message:
/// while they show, unless a live card already says Max is at work.
func showsChatTypingRow(_ transcript: ChatTranscript) -> Bool {
    showsChatTypingIndicator(transcript) && liveWatchKind(for: transcript) == nil
}

/// The typing dots stand in for the whole run — while Max works and while a
/// reply is still being collected — until the bubble pops in. An approval
/// or secret card asks its own question, so the dots step aside for it.
func showsChatTypingIndicator(_ transcript: ChatTranscript) -> Bool {
    transcript.isRunning && !transcript.hasPendingApproval
        && !transcript.hasPendingSecretRequest && !transcript.hasPendingHelp
}

/// Whether the transcript has nothing to show yet: no message, card, run
/// or failure. The screen fills that space with a spinner while the chat
/// loads, and with a quiet prompt in a new chat.
func showsChatEmptyState(_ transcript: ChatTranscript) -> Bool {
    transcript.messages.isEmpty
        && !transcript.approvals.contains { $0.status != .allowed }
        && transcript.secretRequests.isEmpty && transcript.helpRequests.isEmpty
        && transcript.refusedSteps.isEmpty
        && !transcript.isRunning
        && transcript.failure == nil
}
