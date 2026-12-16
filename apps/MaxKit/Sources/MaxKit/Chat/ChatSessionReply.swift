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
            || !message.mailCards.isEmpty || !message.officeFileCards.isEmpty
            || !message.messageDraftCards.isEmpty
    }

    /// Sets the message the next send replies to, replacing any
    /// earlier target, and opens the focus layer on it (task 926);
    /// the typed draft stays, focus goes to the composer.
    public func beginReply(to message: ChatMessage) {
        guard let conversationID, canReply(to: message) else { return }
        replyTarget = messageReplyTarget(for: message, conversationID: conversationID)
        isReplyFocusPresented = true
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

    /// Sets the card the next message replies to, opens the focus layer
    /// on it and puts the keyboard in the composer. A second card replaces it.
    public func replyToCard(_ card: RichCard, in list: CardList) {
        guard let conversationID, canCompose, !list.messageID.isEmpty else { return }
        replyTarget = cardReplyTarget(for: card, in: list, conversationID: conversationID)
        isReplyFocusPresented = true
        isComposerFocusRequested = true
    }

    /// Closes the focus layer without sending (task 926): draft and
    /// target return to the main composer as the armed chip.
    public func closeReplyFocus() {
        isReplyFocusPresented = false
    }

    /// Reopens the focus layer on the chip's target, draft untouched.
    public func reopenReplyFocus() {
        guard visibleReplyTarget != nil else { return }
        isReplyFocusPresented = true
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
        isReplyFocusPresented = false
    }

    /// A question choice (task 720): the label goes out as its own
    /// message replying to the message that asked, never through the
    /// composer. A draft, an edit in progress, a post under review and
    /// the attachment chips are left exactly as they were, so choosing
    /// can never revise the message being edited or send its files.
    public func answerQuestion(
        _ question: AskQuestion, option: QuestionOption, in message: ChatMessage
    ) async {
        guard let conversationID, canCompose, !isReadOnly, !question.isAnswered,
              let current = transcript.messages.first(where: { $0.id == message.id }),
              current.questions.contains(where: { $0.id == question.id && !$0.isAnswered })
        else { return }
        await sendCardAction(
            text: option.label,
            target: messageReplyTarget(for: current, conversationID: conversationID)
        )
    }

    /// "Buy with Max" (task 720): its own message replying to the card,
    /// sent at once and isolated from the composer, so a typed draft, an
    /// edit, a post under review and ready attachment chips stay put and
    /// no unrelated chip rides along. The engine's approval gate handles
    /// any payment; the app shows no payment UI.
    public func buyWithMax(_ card: RichCard, in list: CardList) async {
        guard let conversationID, canCompose, !isReadOnly, !list.messageID.isEmpty
        else { return }
        let request = String(localized: "Buy this for me", table: "Chat", bundle: .module)
        await sendCardAction(
            text: request,
            target: cardReplyTarget(for: card, in: list, conversationID: conversationID)
        )
    }
}
