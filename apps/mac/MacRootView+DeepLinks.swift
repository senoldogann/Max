import MaxKit

/// `max://` links and App Intents, on the Mac.
///
/// An ask goes to the chat: the question is typed into the composer and sent
/// at once when nothing was there. A show switches the sidebar row, so the
/// link opens the same screen a click does. A conversation opens that
/// chat, so a link copied from the phone lands where it landed there.
extension MacRootView {
    func handleDeepLink(_ link: MaxDeepLink) {
        switch link {
        case .ask(let question):
            askInChat(question)
        case .show(let screen):
            selection = Destination(screen)
        case .conversation(let id, let runID):
            openSideChat(id, runID: runID)
        }
    }

    private func askInChat(_ question: MaxQuestion) {
        selection = .chat
        guard let session = connection.session else { return }
        Task { await session.ask(question) }
    }
}

extension Destination {
    /// The sidebar row for a screen a link names. The Mac has every screen a
    /// link can carry.
    init(_ screen: MaxScreen) {
        switch screen {
        case .chat: self = .chat
        case .activity: self = .activity
        case .feed: self = .feed
        case .ideas: self = .ideas
        case .goals: self = .goals
        case .schedules: self = .schedules
        }
    }
}
