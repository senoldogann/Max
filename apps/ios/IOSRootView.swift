import MaxKit
import SwiftUI

/// The five icon-only tabs from `docs/design.md`, with the drawer, the profile and settings.
///
/// Chat, Feed, Ideas and Goals run on the connection's client; without a
/// connection they show why. Library still shows sample content.
struct IOSRootView: View {
    @State private var connection: IOSConnection
    /// Hands the app back to pairing once this iPhone is no longer paired.
    let onUnpaired: () -> Void
    @Environment(\.scenePhase) private var scenePhase
    /// Guards `reconnect()` against a second run while one is in flight.
    @State private var isConnecting = false
    @State private var chatSession: ChatSession?
    @State private var sideChatList: SideChatList?
    @State private var goalsSession: GoalsSession?
    @State private var feedSession: FeedSession?
    @State private var ideasSession: IdeasSession?
    @State private var selection: Destination = .chat
    /// The drawer's search text, kept here so it survives the drawer closing.
    @State private var drawerSearchText = ""
    @State private var isDrawerPresented = false
    /// The profile sheet while it is shown, keyed by the segment it opens on: activity, or
    /// schedules after an accepted schedule idea. The sheet reads the segment from the item,
    /// so it never opens on a stale one.
    @State private var profileSheetSegment: ProfileSegmentedBar.Segment?
    @State private var isSettingsPresented = false
    /// The live screen's width, for the drawer's slide. Measured from the screen itself.
    @State private var containerWidth: CGFloat = 0

    init(connection: IOSConnection, onUnpaired: @escaping () -> Void) {
        _connection = State(initialValue: connection)
        self.onUnpaired = onUnpaired
        switch connection {
        case .connected(let client):
            _chatSession = State(initialValue: ChatSession(
                client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory()
            ))
            _sideChatList = State(initialValue: SideChatList(client: client))
            _goalsSession = State(initialValue: GoalsSession(client: client))
            _feedSession = State(initialValue: FeedSession(client: client, limit: 50))
            _ideasSession = State(initialValue: IdeasSession(client: client))
        case .offline(let session, _):
            _chatSession = State(initialValue: session)
            _sideChatList = State(initialValue: nil)
            _goalsSession = State(initialValue: nil)
            _feedSession = State(initialValue: nil)
            _ideasSession = State(initialValue: nil)
        case .unpaired, .unavailable:
            _chatSession = State(initialValue: nil)
            _sideChatList = State(initialValue: nil)
            _goalsSession = State(initialValue: nil)
            _feedSession = State(initialValue: nil)
            _ideasSession = State(initialValue: nil)
        }
    }

    /// The chat session's live state, sleeping without a connection.
    private var avatarState: AvatarState {
        chatSession?.avatarState ?? .sleeping
    }

    /// Probes the engine before the chat opens, so a phone that cannot reach
    /// maxd shows its cached chat read-only like the Mac, instead of the
    /// sessions' own failures on every tab.
    private func connectAndStart() async {
        chatSession?.setForegroundActive(scenePhase == .active)
        if case .connected(let client) = connection, let session = chatSession {
            do {
                _ = try await client.serverInfo()
            } catch {
                if isConnectionError(error) {
                    switchToOffline(session: session, reason: error.localizedDescription)
                }
            }
        }
        await chatSession?.start()
    }

    /// Reconnects after the engine came back or the token was rejected: a
    /// fresh client from the token maxd last wrote, fresh sessions, and the
    /// draft the chat it replaced was holding.
    private func reconnect() async {
        guard !isConnecting else { return }
        isConnecting = true
        defer { isConnecting = false }
        let draft = chatSession?.draft
        let dictated = chatSession?.draftIsDictated == true
        chatSession?.stopWatching()
        switch IOSConnection.connect() {
        case .connected(let client):
            chatSession = ChatSession(
                client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory()
            )
            sideChatList = SideChatList(client: client)
            goalsSession = GoalsSession(client: client)
            feedSession = FeedSession(client: client, limit: 50)
            ideasSession = IdeasSession(client: client)
            connection = .connected(client)
        case .offline:
            // connect() never returns offline; the chat keeps its session.
            break
        case .unpaired:
            onUnpaired()
            return
        case .unavailable(let reason):
            chatSession = nil
            sideChatList = nil
            goalsSession = nil
            feedSession = nil
            ideasSession = nil
            connection = .unavailable(reason)
        }
        chatSession?.setForegroundActive(scenePhase == .active)
        await chatSession?.start()
        if let draft, !draft.isEmpty {
            chatSession?.restoreDraft(draft, dictated: dictated)
        }
    }

    /// Moves a live chat that lost maxd to the offline state: the other tabs
    /// show why they have nothing, and the chat keeps its session, so the
    /// draft and the transcript survive the move.
    private func switchToOffline(session: ChatSession, reason: String) {
        sideChatList = nil
        goalsSession = nil
        feedSession = nil
        ideasSession = nil
        connection = .offline(session, reason)
    }

    var body: some View {
        ZStack(alignment: .leading) {
            mainScreen
            if isDrawerPresented {
                drawerScrim
                drawer(width: DrawerLayout.drawerWidth(containerWidth: containerWidth))
            }
        }
        .animation(.snappy(duration: 0.28), value: isDrawerPresented)
        .task { await connectAndStart() }
        .onChange(of: scenePhase) { _, phase in
            chatSession?.setForegroundActive(phase == .active)
        }
        .modifier(IOSDiagnosticsHooks(selection: selection))
        .sheet(item: $profileSheetSegment) { segment in
            ProfileSheet(
                avatarState: avatarState,
                connection: connection,
                chatSession: chatSession,
                initialSegment: segment,
                onOpenConversation: openConversation
            )
                .presentationDetents([.large])
        }
        .sheet(isPresented: $isSettingsPresented) {
            SettingsSheet(connection: connection, onUnpaired: {
                isSettingsPresented = false
                chatSession?.stopWatching()
                onUnpaired()
            })
                .presentationDetents([.large])
        }
    }

    /// The live screen. While the drawer is open it slides right and takes rounded corners.
    /// Closed, it keeps its own shape and safe area, so the tab bar is never clipped at the bottom.
    private var mainScreen: some View {
        tabs
            .onGeometryChange(for: CGFloat.self, of: { proxy in proxy.size.width }, action: { width in
                containerWidth = width
            })
            .offset(
                x: isDrawerPresented
                    ? DrawerLayout.mainScreenOffset(containerWidth: containerWidth)
                    : 0
            )
            .modifier(MainScreenClip(isOpen: isDrawerPresented))
            .allowsHitTesting(!isDrawerPresented)
            .accessibilityHidden(isDrawerPresented)
    }

    // MARK: - Tabs

    private var tabs: some View {
        TabView(selection: $selection) {
            Tab(value: Destination.chat) {
                screen(for: .chat)
            } label: {
                tabLabel(for: .chat)
            }
            Tab(value: Destination.feed) {
                screen(for: .feed)
            } label: {
                tabLabel(for: .feed)
            }
            Tab(value: Destination.ideas) {
                screen(for: .ideas)
            } label: {
                tabLabel(for: .ideas)
            }
            Tab(value: Destination.goals) {
                screen(for: .goals)
            } label: {
                tabLabel(for: .goals)
            }
            Tab(value: Destination.library) {
                screen(for: .library)
            } label: {
                tabLabel(for: .library)
            }
        }
        .tint(MaxTheme.ColorToken.textPrimary.color)
        .tabBarMinimizeBehavior(.never)
    }

    /// The tab's icon, with its title kept for VoiceOver.
    private func tabLabel(for destination: Destination) -> some View {
        destination.icon.image
            .accessibilityLabel(destination.title)
    }

    private func screen(for destination: Destination) -> some View {
        NavigationStack {
            content(for: destination)
                .mainScreenChrome(
                    avatarState: avatarState,
                    contextIcon: .more,
                    contextLabel: String(localized: "Open the profile"),
                    onMenu: openDrawer,
                    onContext: openProfile
                )
        }
    }

    @ViewBuilder
    private func content(for destination: Destination) -> some View {
        switch destination {
        case .chat:
            if let chatSession {
                ChatScreen(session: chatSession)
                    .onChange(of: chatSession.connectionState) { _, state in
                        switch state {
                        case .lost:
                            switchToOffline(
                                session: chatSession,
                                reason: chatSession.lastConnectionError ?? ""
                            )
                        case .staleToken:
                            Task { await reconnect() }
                        case .live:
                            break
                        }
                    }
                    .onChange(of: chatSession.isConnected) { _, connected in
                        if connected, case .offline = connection {
                            Task { await reconnect() }
                        }
                    }
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .feed:
            if let feedSession {
                FeedScreen(session: feedSession, onOpenConversation: openConversation)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .ideas:
            if let ideasSession {
                IdeasScreen(session: ideasSession, onAccepted: openAcceptedIdea)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .goals:
            if let goalsSession {
                MaxKit.GoalsScreen(session: goalsSession)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .library:
            LibraryScreen()
        }
    }

    // MARK: - Drawer

    /// A light dim over the live screen. The drawer slides over the screen, so the screen
    /// stays visible at the right edge and never turns into a grey blur.
    private var drawerScrim: some View {
        Color.black
            .opacity(MaxTheme.Shadow.scrimOpacity)
            .ignoresSafeArea()
            .contentShape(Rectangle())
            .onTapGesture(perform: closeDrawer)
            .accessibilityLabel("Close the menu")
            .transition(.opacity)
    }

    private func drawer(width: CGFloat) -> some View {
        DrawerView(
            tabs: Destination.allCases.map(\.drawerTab),
            selectedID: selection.rawValue,
            sideChats: sideChatList?.rows ?? [],
            sideChatsFailure: sideChatList?.failure,
            searchText: $drawerSearchText,
            onSelect: select,
            onSearch: { text in sideChatList?.setQuery(text) },
            onOpenSideChat: openSideChat,
            onRenameSideChat: renameSideChat,
            onSettings: { openSettingsFromDrawer() },
            onNewChat: { openNewChatFromDrawer() }
        )
        .frame(width: width, alignment: .leading)
        .frame(maxHeight: .infinity, alignment: .top)
        .background {
            // The shadow hugs the panel's own shape. On the container it would draw a glow
            // around every label and icon.
            MaxTheme.ColorToken.background.color
                .ignoresSafeArea()
                .shadow(
                    color: .black.opacity(MaxTheme.Shadow.drawerOpacity),
                    radius: MaxTheme.Shadow.drawerRadius,
                    x: MaxTheme.Shadow.drawerX
                )
        }
        .transition(.move(edge: .leading))
    }

    private func select(_ id: String) {
        guard let destination = Destination(rawValue: id) else { return }
        selection = destination
        closeDrawer()
    }

    private func openNewChatFromDrawer() {
        selection = .chat
        closeDrawer()
        Task { await chatSession?.startNewConversation() }
    }

    /// Opens one side chat in the Chat tab and closes the drawer.
    private func openSideChat(_ id: String) {
        selection = .chat
        closeDrawer()
        Task { await chatSession?.open(conversationID: id) }
    }

    private func renameSideChat(id: String, title: String) {
        Task { await sideChatList?.rename(id: id, title: title) }
    }

    private func openSettingsFromDrawer() {
        closeDrawer()
        isSettingsPresented = true
    }

    /// Opens the drawer and loads its side chats for the chat that is open now.
    private func openDrawer() {
        isDrawerPresented = true
        Task {
            await sideChatList?.load(
                openConversationID: chatSession?.openConversationID, query: drawerSearchText
            )
        }
    }

    private func closeDrawer() {
        isDrawerPresented = false
    }

    private func openProfile() {
        profileSheetSegment = .activity
    }

    /// Opens one conversation in the Chat tab, from a feed row or an
    /// accepted chat idea.
    private func openConversation(_ id: String) {
        selection = .chat
        Task { await chatSession?.open(conversationID: id) }
    }

    /// Switches to what an accepted idea created: its chat, or Schedules
    /// in the profile sheet, where the saved schedule waits paused for
    /// review.
    private func openAcceptedIdea(_ accepted: AcceptedIdea) {
        switch accepted {
        case .chat(let conversationID, _):
            openConversation(conversationID)
        case .schedule:
            profileSheetSegment = .schedules
        }
    }
}

#Preview {
    IOSRootView(connection: .unavailable("Pair this iPhone with Max on your Mac."), onUnpaired: {})
}
