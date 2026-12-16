import Foundation

/// Replying to a message or a result card (`docs/rich-replies.md`,
/// "Replying to a message"): the chip above the composer, and "Buy with
/// Max".
extension ChatSession {
    /// Whether Reply is offered on this message (task 275). Only a
    /// message the engine holds can be named: a locally queued or
    /// review-bound owner message and the reply still streaming have
    /// no stored row yet, a scheduled event line is not a bubble, and
    /// an empty message has nothing to quote. While an edit owns the
    /// composer the chip would hide, so Reply waits.
    func canReply(to message: ChatMessage) -> Bool {
        guard conversationID != nil, canCompose, editingMessageID == nil,
            !message.needsSendReview, !message.isScheduledEvent,
            message.id != transcript.collectingReplyID,
            !(message.runState == .queued && message.runID == nil)
        else { return false }
        return !message.text.isEmpty || !message.pictures.isEmpty
            || !message.cardLists.isEmpty || !message.questions.isEmpty
            || !message.mailCards.isEmpty
    }

    /// Sets the message the next send replies to, replacing any
    /// earlier target; the typed draft stays, focus goes to the composer.
    public func beginReply(to message: ChatMessage) {
        guard let conversationID, canReply(to: message) else { return }
        replyTarget = messageReplyTarget(for: message, conversationID: conversationID)
        isComposerFocusRequested = true
    }

    /// The Mac keyboard shortcut: reply to the most recent message
    /// that can be replied to, there being no message selection.
    public func beginReplyToLatestMessage() {
        guard let message = transcript.messages.last(where: { canReply(to: $0) })
        else { return }
        beginReply(to: message)
    }

    /// Whether the shortcut has a message to name, so it disables
    /// itself instead of swallowing the key.
    var canReplyToLatestMessage: Bool {
        transcript.messages.contains { canReply(to: $0) }
    }

    /// Sets the card the next message replies to and puts the keyboard in
    /// the composer. A second card replaces the first.
    public func replyToCard(_ card: RichCard, in list: CardList) {
        guard let conversationID, canCompose, !list.messageID.isEmpty else { return }
        replyTarget = cardReplyTarget(for: card, in: list, conversationID: conversationID)
        isComposerFocusRequested = true
    }

    /// The chip's card, only while it belongs to the open chat.
    public var visibleReplyTarget: ChatReplyTarget? {
        guard let conversationID, replyToField(target: replyTarget, conversationID: conversationID) != nil
        else { return nil }
        return replyTarget
    }

    /// The chip's ×, and Escape on the Mac.
    public func clearReplyTarget() {
        replyTarget = nil
    }

    /// "Buy with Max": replies to the card with "Buy this for me". It sends
    /// at once when the composer is empty; with text the owner typed, or a
    /// message under review or edit, the request goes into the composer
    /// instead, so nothing the owner wrote is replaced. The engine's
    /// approval gate handles any payment; the app shows no payment UI.
    public func buyWithMax(_ card: RichCard, in list: CardList, language: String) async {
        guard conversationID != nil, canCompose, !isReadOnly else { return }
        replyToCard(card, in: list)
        guard replyTarget != nil else { return }
        let request = String(localized: "Buy this for me", table: "Chat", bundle: .module)
        switch buyWithMaxAction(
            draft: draft, isEditing: editingMessageID != nil, isReviewingPost: retryPost != nil
        ) {
        case .sendNow:
            restoreDraft(request, dictated: false)
            await queueDraft(spoken: false, language: language, slash: nil)
        case .putInComposer:
            insertIntoComposer(request)
        }
    }
}
