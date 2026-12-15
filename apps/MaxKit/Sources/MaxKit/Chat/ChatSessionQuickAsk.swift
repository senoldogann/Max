import Foundation

/// Where a quick-ask question ended up in the open chat.
public enum QuickAskDelivery: Equatable, Sendable {
    /// The chat queued the question as the owner's message, like a typed send.
    case sent
    /// The question waits in the composer, with the chat's own failure or
    /// offline notice beside it, for the owner to send. Nothing is lost.
    case inComposer
}

extension ChatSession {
    /// Sends a question that came from the quick-ask panel as the owner's
    /// next message in the open chat, through the same path a typed send
    /// takes: the pending-message journal, the queue and the reply stream.
    ///
    /// Only an empty composer is used for the send. When the owner is
    /// writing something, their draft is never replaced or sent by
    /// surprise: the question joins it on a new line and waits there. The
    /// same happens when maxd is unreachable (the composer is disabled) or
    /// the send fails before the message is queued, so the question always
    /// stays visible.
    @discardableResult
    public func sendQuickAsk(_ question: String, language: String) async -> QuickAskDelivery {
        let held = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        // Pending chips are a held draft too: the question never
        // claims them as its own attachments.
        guard held.isEmpty, pendingAttachments.isEmpty, !isReadOnly else {
            insertIntoComposer(question)
            return .inComposer
        }
        let text = question.trimmingCharacters(in: .whitespacesAndNewlines)
        restoreDraft(text, dictated: false)
        await send(spoken: false, language: language)
        guard draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            isComposerFocusRequested = true
            return .inComposer
        }
        return .sent
    }
}
