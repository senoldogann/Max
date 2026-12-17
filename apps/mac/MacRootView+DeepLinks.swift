import MaxKit

/// `max://` links and App Intents, on the Mac.
///
/// An ask goes to the chat: the question is typed into the composer and sent
/// at once when nothing was there. A show switches the sidebar row, so the
/// link opens the same screen a click does. A conversation opens that
/// chat, so a link copied from the phone lands where it landed there.
/// A compose opens the chat with the composer focused, and Approvals
/// is the inspector panel, not a sidebar row (task 456).
extension MacRootView {
    /// A link that needs the chat session waits for it instead of
    /// dropping while the first connect is still answering (task 751);
    /// a show link switches the sidebar row at once.
    func handleDeepLink(_ link: MaxDeepLink) {
        for ready in pendingSessionLinks.offer(link, sessionReady: connection.session != nil) {
            handleReadyDeepLink(ready)
        }
    }

    /// The session arrived: handle what waited for it, oldest first.
    func flushPendingSessionLinks() {
        guard connection.session != nil else { return }
        for link in pendingSessionLinks.sessionBecameReady() {
            handleReadyDeepLink(link)
        }
    }

    private func handleReadyDeepLink(_ link: MaxDeepLink) {
        switch link {
        case .ask(let question):
            askInChat(question)
        case .compose:
            selection = .chat
            connection.session?.requestComposerFocus()
        case .show(.approvals):
            openApprovalsPanel(approvalID: nil)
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
    /// The sidebar row for a screen a link names. Approvals has no
    /// row — it is the inspector panel, routed before this — so it
    /// lands on the chat the panel opens over.
    init(_ screen: MaxScreen) {
        switch screen {
        case .chat, .approvals: self = .chat
        case .activity: self = .activity
        case .feed: self = .feed
        case .ideas: self = .ideas
        case .goals: self = .goals
        case .schedules: self = .schedules
        }
    }
}
