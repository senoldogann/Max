import MaxKit

/// `max://` links, App Intents and profile-sheet opening, on the iPhone.
///
/// An ask goes to the chat. A show opens the tab it names; Activity and
/// Schedules are not tabs here, so they open the profile sheet on their
/// segment, which is where those screens live on the phone. A
/// conversation opens that chat, as a tapped Live Activity asks
/// (task 617), the same landing as a finished run's push. A compose
/// opens the chat with the composer focused, and Approvals is the
/// profile sheet's segment, as a tapped approval push lands
/// (task 456).
extension IOSRootView {
    /// A link that needs the chat session waits for it instead of
    /// dropping while the first connect is still answering (task 751);
    /// a show link opens its tab at once.
    func handleDeepLink(_ link: MaxDeepLink) {
        for ready in pendingSessionLinks.offer(link, sessionReady: chatSession != nil) {
            handleReadyDeepLink(ready)
        }
    }

    /// The session arrived: handle what waited for it, oldest first.
    func flushPendingSessionLinks() {
        guard chatSession != nil else { return }
        for link in pendingSessionLinks.sessionBecameReady() {
            handleReadyDeepLink(link)
        }
    }

    private func handleReadyDeepLink(_ link: MaxDeepLink) {
        switch link {
        case .ask(let question):
            askInChat(question)
        case .compose:
            closeDrawer()
            selection = .chat
            chatSession?.requestComposerFocus()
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
            presentProfile(segment: .activity)
        case .schedules:
            presentProfile(segment: .schedules)
        case .approvals:
            presentProfile(segment: .approvals)
        }
    }

    /// Asks for the profile sheet on `segment`, wherever the sheets
    /// stand now: presented at once, switched in place when the
    /// profile is already up, left alone when it already shows the
    /// segment, or queued behind Settings dismissing
    /// (task 433, M98; the decision is `profileSheetPresentation` in
    /// MaxKit). Every profile opening goes through here.
    func presentProfile(segment: ProfileSegmentedBar.Segment) {
        switch profileSheetPresentation(
            requested: segment,
            presentedSegment: profileSheetSegment,
            isSettingsPresented: isSettingsPresented
        ) {
        case .present(let segment), .switchSegment(let segment):
            profileSheetSegment = segment
        case .alreadyShowing:
            break
        case .presentAfterSettingsDismisses(let segment):
            pendingProfileSegment = segment
            isSettingsPresented = false
        }
    }
}
