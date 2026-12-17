import Foundation

extension ChatSession {
    /// Whether the composer takes text: while maxd answers, and also while
    /// it is unreachable in a chat that exists, where the message waits in
    /// the journal and goes out when the connection is back.
    public var canCompose: Bool {
        !isReadOnly || mayComposeOffline(connectionState: connectionState, conversationID: conversationID)
    }

    /// Puts `text` in the composer for the owner to edit and send, and asks
    /// the composer to take focus. It never sends. An empty draft is
    /// replaced; a typed one is kept with `text` on a new line, as
    /// `composerDraft(inserting:existingDraft:)` decides.
    public func insertIntoComposer(_ text: String) {
        let hadDraft = !draft.isEmpty
        setDraft(composerDraft(inserting: text, existingDraft: draft))
        // Suggested text never arms a skill the owner did not put here.
        if !hadDraft { markRestoredSkillDraftForReview() }
        isComposerFocusRequested = true
    }

    /// Asks the composer to take focus without touching the draft:
    /// where a `max://compose` link lands (task 456).
    public func requestComposerFocus() {
        isComposerFocusRequested = true
    }

    /// The composer took focus, so the request is done.
    public func composerFocusHandled() {
        isComposerFocusRequested = false
    }
}
