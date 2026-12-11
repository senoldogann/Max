import Foundation

extension ChatSession {
    /// Puts `text` in the composer for the owner to edit and send, and asks
    /// the composer to take focus. It never sends. An empty draft is
    /// replaced; a typed one is kept with `text` on a new line, as
    /// `composerDraft(inserting:existingDraft:)` decides.
    public func insertIntoComposer(_ text: String) {
        setDraft(composerDraft(inserting: text, existingDraft: draft))
        isComposerFocusRequested = true
    }

    /// The composer took focus, so the request is done.
    public func composerFocusHandled() {
        isComposerFocusRequested = false
    }
}
