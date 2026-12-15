import MaxKit

/// `max://` links and App Intents, on the iPhone.
///
/// An ask goes to the chat. A show opens the tab it names; Activity and
/// Schedules are not tabs here, so they open the profile sheet on their
/// segment, which is where those screens live on the phone. A
/// conversation opens that chat, as a tapped Live Activity asks
/// (task 617), the same landing as a finished run's push.
extension IOSRootView {
    func handleDeepLink(_ link: MaxDeepLink) {
        switch link {
        case .ask(let question):
            askInChat(question)
        case .show(let screen):
            show(screen)
        case .conversation(let id, let runID):
            closeDrawer()
            isSettingsPresented = false
            profileSheetSegment = nil
            selection = .chat
            Task { await chatSession?.open(conversationID: id, scrollToRunID: runID) }
        }
    }

    private func askInChat(_ question: MaxQuestion) {
        closeDrawer()
        selection = .chat
        guard let chatSession else { return }
        Task { await chatSession.ask(question) }
    }

    private func show(_ screen: MaxScreen) {
        closeDrawer()
        switch screen {
        case .chat: selection = .chat
        case .feed: selection = .feed
        case .ideas: selection = .ideas
        case .goals: selection = .goals
        case .activity:
            isSettingsPresented = false
            profileSheetSegment = .activity
        case .schedules:
            isSettingsPresented = false
            profileSheetSegment = .schedules
        }
    }
}
