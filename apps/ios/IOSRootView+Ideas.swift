import MaxKit

extension IOSRootView {
    /// Starts a new chat for a fixed starter, leaving its prompt unsent in
    /// the composer. The existing insertion path keeps any typed draft.
    func composeInNewChat(_ text: String) {
        closeDrawer()
        selection = .chat
        chatSession?.startNewConversation()
        chatSession?.insertIntoComposer(text)
    }
}
