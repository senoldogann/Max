import Foundation

/// Every visible item has its own identity in the lazy chat stack.
/// The reply segment still being collected has no row: it pops in whole
/// once it completes, and the typing indicator stands in until then.
enum ChatTimelineRow: Identifiable, Equatable {
    enum ID: Hashable {
        case message(UUID)
        case approval(String)
        /// The rows under the last message share the scroll targets'
        /// identity type, so the scroll position can anchor on any row.
        case typingIndicator
        case liveBrowserCard
    }

    case message(ChatMessage)
    case approval(ChatApproval)

    var id: ID {
        switch self {
        case .message(let message): .message(message.id)
        case .approval(let approval): .approval(approval.id)
        }
    }
}

func chatTimelineRows(_ transcript: ChatTranscript) -> [ChatTimelineRow] {
    let approvals = Dictionary(grouping: transcript.approvals, by: \.afterMessageID)
    var rows = approvals[nil, default: []].map(ChatTimelineRow.approval)

    for message in transcript.messages where isChatReplyVisible(message, in: transcript) {
        rows.append(.message(message))
        rows.append(contentsOf: approvals[message.id, default: []].map(ChatTimelineRow.approval))
    }
    return rows
}

/// A reply shows only once its segment is complete; the owner's messages
/// and finished replies always show.
func isChatReplyVisible(_ message: ChatMessage, in transcript: ChatTranscript) -> Bool {
    message.id != transcript.collectingReplyID
}

/// The last message the owner can see, for scrolling to a bubble as it pops in.
func lastVisibleChatMessageID(_ transcript: ChatTranscript) -> UUID? {
    transcript.messages.last { isChatReplyVisible($0, in: transcript) }?.id
}

/// The typing dots stand in for the whole run — while Max works and while a
/// reply is still being collected — until the bubble pops in. An approval
/// card asks its own question, so the dots step aside for it.
func showsChatTypingIndicator(_ transcript: ChatTranscript) -> Bool {
    transcript.isRunning && !transcript.hasPendingApproval
}

/// Whether the transcript has nothing to show yet: no message, card, run
/// or failure. The screen fills that space with a spinner while the chat
/// loads, and with a quiet prompt in a new chat.
func showsChatEmptyState(_ transcript: ChatTranscript) -> Bool {
    transcript.messages.isEmpty && transcript.approvals.isEmpty && !transcript.isRunning
        && transcript.failure == nil
}
