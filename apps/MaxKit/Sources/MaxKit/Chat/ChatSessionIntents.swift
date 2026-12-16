import Foundation

extension ChatSession {
    /// A question from Siri, the Shortcuts app or a `max://ask` link.
    ///
    /// It goes into the composer. It sends at once only when the composer
    /// was empty and nothing else owns it, so a draft the owner typed is
    /// never sent with it; an edit in progress, ready attachment chips or
    /// a post under review also hold it in the composer (task 720),
    /// instead of the generic send revising the edited message or
    /// claiming the chips. With a draft in the field the question waits
    /// there on a new line, exactly as a clicked idea does. An ask that
    /// cannot send (Max offline, a read-only chat) leaves the question in
    /// the composer rather than losing it.
    public func ask(_ question: MaxQuestion) async {
        let sendsAtOnce = !ComposerSendRule.canSend(draft)
            && editingMessageID == nil && pendingAttachments.isEmpty && retryPost == nil
        insertIntoComposer(question.text)
        guard sendsAtOnce else { return }
        await send(
            spoken: false,
            language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main),
            source: .intent
        )
    }
}
