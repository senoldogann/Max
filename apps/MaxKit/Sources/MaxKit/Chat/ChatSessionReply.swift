import Foundation

/// Replying to a message (task 275), on `ChatSession`.
///
/// One pending target at a time: a second swipe or menu choice
/// replaces it, the chip's × and Escape clear it, and it leaves the
/// composer when the message queues — the sent bubble's quote is
/// then the one place the target shows.
extension ChatSession {
    /// Whether the engine takes `reply_to` on a send. Nil before a
    /// version check, and on an engine that predates it: either way
    /// no swipe, chip or menu item shows, so the field is never sent
    /// to an engine that would refuse it as unknown.
    var engineHasMessageReply: Bool {
        engineInfo?.messageReply == true
    }

    /// Whether this message can be replied to now: stored on the
    /// engine (a queued bubble's id is not there yet on the legacy
    /// route, and its words may still change), not a scheduled event,
    /// and not while an edit holds the composer.
    func canReply(to message: ChatMessage) -> Bool {
        guard engineHasMessageReply, !isReadOnly, editingMessageID == nil else {
            return false
        }
        return message.runID != nil && !message.needsSendReview
            && !message.isScheduledEvent
            && (!message.text.isEmpty || !message.cardLists.isEmpty
                || !message.questions.isEmpty || !message.pictures.isEmpty)
    }

    /// Points the next send at `message`, or at one card or option
    /// inside it. The draft is untouched; the composer takes focus.
    public func beginReply(
        to message: ChatMessage, itemID: String? = nil,
        optionID: String? = nil, cardURL: String? = nil, snippet: String? = nil
    ) {
        guard canReply(to: message) else { return }
        replyTarget = ChatReplyTarget(
            messageID: message.id, itemID: itemID, optionID: optionID,
            cardURL: cardURL, authorIsOwner: message.role.isOwner,
            snippet: snippet ?? replySnippet(message.text)
        )
        isComposerFocusRequested = true
    }

    public func clearReply() {
        replyTarget = nil
    }

    /// Answers a question with the option's exact label, naming the
    /// option in `reply_to` when the engine takes it. A half-typed
    /// draft and a pending chip survive: the label queues as its own
    /// message, never through the composer.
    func answerQuestion(message: ChatMessage, question: AskQuestion, option: QuestionOption) async {
        guard !isReadOnly, !question.isAnswered, editingMessageID == nil else { return }
        let target = engineHasMessageReply
            ? ChatReplyTarget(
                messageID: message.id, itemID: question.id, optionID: option.id,
                authorIsOwner: false, snippet: replySnippet(question.question)
            )
            : nil
        let keptDraft = draft
        let keptDictated = draftIsDictated
        restoreDraft(option.label, dictated: false)
        await queueDraft(
            spoken: false, language: "", slash: nil, replaceReviewed: false,
            replyTo: target
        )
        if draft.isEmpty {
            restoreDraft(keptDraft, dictated: keptDictated)
        }
    }
}
