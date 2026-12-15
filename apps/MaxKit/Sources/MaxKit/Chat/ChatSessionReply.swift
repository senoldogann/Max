import Foundation

/// Replying to a result card (task 642, `docs/rich-replies.md`, "Replying
/// to a message"): the chip above the composer, and "Buy with Max".
extension ChatSession {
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
