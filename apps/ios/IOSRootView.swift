import MaxKit
import SwiftUI

/// The four icon-only tabs from `docs/design.md`, with the drawer, the profile and settings.
///
/// Chat, Feed, Ideas and Goals run on the connection's client; without a
/// connection they show why.
struct IOSRootView: View {
    /// Push registration and notification taps, owned by the app delegate.
    let push: PushRegistrar
    @State var connection: IOSConnection
    /// Hands the app back to pairing once this iPhone is no longer paired.
    let onUnpaired: () -> Void
    @Environment(\.scenePhase) var scenePhase
    /// Guards `reconnect(trigger:)` against a second run while one is in
    /// flight, queueing the request instead of dropping it. The connection
    /// state and sessions below are internal, not private, because the
    /// connection logic lives in `IOSRootView+Connection.swift`.
    @State var reconnectGate = ReconnectGate()
    /// The device token the current session holds, so a reconnect after a
    /// rejection can tell a fresh token from the rejected one.
    @State var currentToken: String?
    @State var chatSession: ChatSession?
    @State var sideChatList: SideChatList?
    @State var goalsSession: GoalsSession?
    @State var feedSession: FeedSession?
    @State var ideasSession: IdeasSession?
    /// Internal, not private, because the report logic in
    /// `IOSRootView+Reports.swift` reads the visible screen and
    /// dismisses sheets before the report sheet opens.
    @State var selection: Destination = .chat
    /// The drawer's search text, kept here so it survives the drawer closing.
    @State var drawerSearchText = ""
    @State var isDrawerPresented = false
    /// The profile sheet while it is shown, keyed by the segment it opens on: activity, or
    /// schedules after an accepted schedule idea. The sheet reads the segment from the item,
    /// so it never opens on a stale one.
    @State var profileSheetSegment: ProfileSegmentedBar.Segment?
    @State var isSettingsPresented = false
    /// Problem reports: the outbox, the shake setting and the sheet.
    @State var reportCenter = IOSReportCenter(defaults: .standard)
    /// A report waiting for the settings or profile sheet to finish
    /// dismissing before it can present.
    @State var pendingReport: IOSReportPresentation?
    /// The live screen's width, for the drawer's slide. Measured from the screen itself.
    @State private var containerWidth: CGFloat = 0

    init(
        connection: IOSConnection,
        onUnpaired: @escaping () -> Void,
        push: PushRegistrar
    ) {
        self.push = push
        _connection = State(initialValue: connection)
        _currentToken = State(initialValue: connection.token)
        self.onUnpaired = onUnpaired
        switch connection {
        case .connected(let client, _):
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

    /// The status inside the chrome's name pill: "Not connected" while the
    /// app has no live connection, else what the open chat's run is doing.
    private var statusLine: ChatStatusLine? {
        guard connection.isConnected else { return notConnectedStatusLine }
        guard let chatSession else { return nil }
        return chatStatusLine(for: chatSession.transcript, locale: .current)
    }

    var body: some View {
        VStack(spacing: 0) {
            if push.showsExplanation {
                PushExplanationRow(
                    onTurnOn: { Task { await push.requestPermission() } },
                    onDismiss: { push.dismissExplanation() }
                )
            }
            ZStack(alignment: .leading) {
                mainScreen
                if isDrawerPresented {
                    drawerScrim
                    drawer(width: DrawerLayout.drawerWidth(containerWidth: containerWidth))
                }
            }
        }
        .animation(.snappy(duration: 0.28), value: isDrawerPresented)
        .modifier(IOSPushHooks(
            push: push,
            onStart: { await connectAndStart() },
            connectedClient: {
                if case .connected(let client, _) = connection { return client }
                return nil
            },
            onDestination: openPushedDestination
        ))
        .onChange(of: scenePhase) { _, phase in
            chatSession?.setForegroundActive(phase == .active)
            if phase == .active {
                retryTailnetOnForeground()
            }
        }
        .modifier(IOSDiagnosticsHooks(selection: selection))
        .modifier(IOSRootSheets(
            avatarState: avatarState,
            connection: connection,
            chatSession: chatSession,
            profileSheetSegment: $profileSheetSegment,
            isSettingsPresented: $isSettingsPresented,
            onOpenConversation: openConversation,
            onUnpaired: onUnpaired,
            unavailableButton: { dismissSheet in
                unavailableButton(for: connection.unavailableAction, dismissSheet: dismissSheet)
            },
            reportCenter: reportCenter,
            onReportProblem: { openReport(screenshotJPEG: UIWindow.keyWindowJPEG()) },
            onSheetDismissed: sheetDismissed
        ))
        .onReceive(NotificationCenter.default.publisher(for: .maxShakeToReport)) {
            openReport(screenshotJPEG: $0.object as? Data)
        }
        .sheet(item: reportCenter.presentationBinding) { reportSheet($0) }
    }

    /// The live screen. While the drawer is open it slides right and takes rounded corners.
    /// Closed, it keeps its own shape and safe area, so the tab bar is never clipped at the bottom.
    /// A rejected token replaces the whole screen: nothing but pairing again can work.
    @ViewBuilder
    private var mainScreen: some View {
        if connection.isTokenRejected {
            tokenRejectedScreen
                .onAppear(perform: closeDrawer)
        } else {
            liveScreen
        }
    }

    private var liveScreen: some View {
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
                    statusLine: statusLine,
                    contextIcon: .more,
                    contextLabel: String(localized: "Open the profile"),
                    onMenu: openDrawer,
                    onContext: profileOpener
                )
        }
    }

    /// What the avatar and the context circle do: open the profile, or
    /// nothing while there is no live connection for it to show.
    private var profileOpener: (() -> Void)? {
        guard connection.isConnected else { return nil }
        return { openProfile() }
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
                            Task { await reconnect(trigger: .tokenRejected(currentToken)) }
                        case .updateNeeded(let side):
                            // The engine changed API version mid-session:
                            // the same unavailable state the version gate
                            // shows at connect, with no retry into 426s.
                            becomeUnavailable(
                                reason: IOSConnection.updateReason(side: side),
                                transition: .unavailableUpdateNeeded(side)
                            )
                        case .live:
                            break
                        }
                    }
                    .onChange(of: chatSession.isConnected) { _, connected in
                        if connected, case .offline = connection {
                            Task { await reconnect(trigger: .engineBack) }
                        }
                    }
            } else {
                unavailableView
            }
        case .feed:
            if let feedSession {
                FeedScreen(session: feedSession, onOpenConversation: openConversation)
            } else {
                unavailableView
            }
        case .ideas:
            if let ideasSession {
                IdeasScreen(session: ideasSession, onAccepted: openAcceptedIdea)
            } else {
                unavailableView
            }
        case .goals:
            if let goalsSession {
                MaxKit.GoalsScreen(session: goalsSession)
            } else {
                unavailableView
            }
        }
    }

    private func openProfile() {
        profileSheetSegment = .activity
    }

    /// Opens the screen a tapped push asked for: an approval opens the
    /// profile sheet on Approvals, a finished run the Feed tab, a blocked
    /// run the profile sheet on Activity.
    private func openPushedDestination(_ destination: PushDestination) {
        closeDrawer()
        switch destination {
        case .approvals:
            isSettingsPresented = false
            profileSheetSegment = .approvals
        case .feed:
            selection = .feed
        case .activity:
            isSettingsPresented = false
            profileSheetSegment = .activity
        }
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
    IOSRootView(
        connection: .unavailable("Pair this iPhone with Max on your Mac.", nil),
        onUnpaired: {},
        push: PushRegistrar(defaults: .standard)
    )
}
