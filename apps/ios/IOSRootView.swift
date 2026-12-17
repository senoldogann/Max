import Foundation
import MaxKit
import SwiftUI

/// The four icon-only tabs from `docs/design/spacing.md`, with the drawer, the profile and settings.
///
/// Chat, Feed, Ideas and Goals run on the connection's client; without a
/// connection they show why.
struct IOSRootView: View {
    /// Push registration and notification taps, owned by the app delegate.
    let push: PushRegistrar
    /// The app's share drain (task 444): bound in
    /// `IOSRootView+Connection.swift`, drained on foreground and
    /// when a chat opens.
    let shareDrain: ShareDrainCoordinator
    /// The connection and its sessions, owned by `IOSAppRoot` alone
    /// (task 433, M94): this view used to copy both into its own state,
    /// so a reconnect installed the new client and sessions here while
    /// the app root kept the first ones. Bindings make every install,
    /// offline move and unavailable move write the one copy.
    @Binding var connection: IOSConnection
    @Binding var sessions: IOSSessions
    /// Hands the app back to pairing once this iPhone is no longer paired.
    let onUnpaired: () -> Void
    let onWaitingForPairing: (PairedCredentials) -> Void
    @State var isLeavingPairing = false
    @State var rejectedPairing: PairedCredentials?
    @Environment(\.scenePhase) var scenePhase
    // This reference survives the root view values held by startup and reconnect tasks.
    @State var chatSceneForeground = ChatSceneForeground()
    /// Tells maxd this iPhone is in the foreground, so a push that
    /// does not need the owner's answer is not sent at all while
    /// they are looking at Max (task 884).
    @State private var presenceReporter = PresenceReporter()
    /// The shared reconnect machine: guards `reconnect(trigger:)`
    /// against a second run, queueing instead of dropping. Internal,
    /// as the connection logic lives in `IOSRootView+Connection.swift`.
    @State var reconnectMachine = ReconnectMachine<ReconnectTrigger>()
    /// Whether the first connect, run by the push hooks' `.task`, has not
    /// ended yet. True from the start: the root always runs it, and a tap
    /// handed over before that `.task` begins waits for it like a tap
    /// during it.
    @State var isFirstConnectRunning = true
    /// A tap on the update notice waiting for the running connect or
    /// reconnect to end, to open Approvals then unless the app became
    /// unavailable. Consumed by `openApprovalsIfTapWaits()`.
    @State var opensApprovalsAfterAttempt = false
    /// The device token the current session holds, so a reconnect after a
    /// rejection can tell a fresh token from the rejected one.
    @State var currentToken: String?
    /// The sessions, read from the one `sessions` value above; the
    /// connection logic replaces that value whole, never one session
    /// at a time.
    var chatSession: ChatSession? { sessions.chat }
    /// Ask and conversation links that arrived before the chat session
    /// (a cold-start Siri request); handled when the session arrives
    /// (task 751, `IOSRootView+DeepLinks.swift`).
    @State var pendingSessionLinks = PendingSessionLinks()
    var sideChatList: SideChatList? { sessions.sideChats }
    var goalsSession: GoalsSession? { sessions.goals }
    var feedSession: FeedSession? { sessions.feed }
    var ideasSession: IdeasSession? { sessions.ideas }
    /// The "What should I call you?" question; nil until the first usable connection.
    @State var ownerNotes: OwnerNotesSession?
    /// The needs-you list and the icon badge count; nil until the first usable connection.
    @State var needsYou: IOSNeedsYouModel?
    /// Whether the Needs you list sheet is showing.
    @State var isNeedsYouPresented = false
    /// The last runs-in-flight count the widget snapshot published;
    /// kept across a failed read (`IOSRootView+NeedsYou.swift`).
    @State var lastKnownWorkingCount = 0
    /// Internal, not private, because the report logic in
    /// `IOSRootView+Reports.swift` reads the visible screen and
    /// dismisses sheets before the report sheet opens.
    @State var selection: Destination = .chat
    /// The drawer's search text, kept here so it survives the drawer closing.
    @State var drawerSearchText = ""
    @State var isDrawerPresented = false
    /// How far the edge pan has dragged the drawer out (task 927); nil
    /// at rest. The settle writes its target here before flipping
    /// `isDrawerPresented`, so panel, scrim and screen move as one.
    @State var drawerDragOffset: CGFloat?
    /// Reduce Motion: the drawer snaps instead of following the finger.
    @Environment(\.accessibilityReduceMotion) var reduceMotion
    /// The profile sheet while it is shown, and the segment it
    /// actually shows: the one it opens on, the one a tapped push
    /// names, or the one the owner picked by hand in the sheet,
    /// which writes back here (task 433, slice 3). One owner, so a
    /// push decision never compares against a stale opening segment.
    @State var profileSheetSegment: ProfileSegmentedBar.Segment?
    /// A profile segment asked for while Settings is up, presented by
    /// `sheetDismissed()` once Settings is gone (task 433, M98).
    @State var pendingProfileSegment: ProfileSegmentedBar.Segment?
    /// The file a tapped soul_changed push asked to see. One tap only: it
    /// clears when the sheet closes or another destination opens, so a later
    /// visit to Soul and Memory shows the two cards alone.
    @State var profileSoulFile: MemoryDocumentFile?
    @State var profileReportSelection: ReportProfileSelection?
    @State var isSettingsPresented = false
    /// Problem reports: the outbox, the shake setting and the sheet.
    @State var reportCenter = IOSReportCenter(defaults: .standard)
    /// Where the main chrome ends, so the report toast floats under it.
    @State private var toastAnchor = ReportToastAnchor()
    /// A report waiting for the settings or profile sheet to finish
    /// dismissing before it can present.
    @State var pendingReport: IOSReportPresentation?
    /// The live screen's width, for the drawer's slide. Measured from the screen itself.
    /// Internal, as the drawer logic in `IOSRootView+Drawer.swift` reads it.
    @State var containerWidth: CGFloat = 0
    /// Offers the open chat or the current tab to the Mac.
    @State private var handoff = IOSHandoff()

    /// `connection` and `sessions` are the app root's one copy, built
    /// there once per connection; this view only borrows them, so a
    /// view SwiftUI re-creates builds nothing and holds no second copy.
    init(
        connection: Binding<IOSConnection>,
        sessions: Binding<IOSSessions>,
        onUnpaired: @escaping () -> Void,
        onWaitingForPairing: @escaping (PairedCredentials) -> Void,
        push: PushRegistrar,
        shareDrain: ShareDrainCoordinator
    ) {
        self.push = push
        self.shareDrain = shareDrain
        _connection = connection
        _sessions = sessions
        _currentToken = State(initialValue: connection.wrappedValue.token)
        self.onUnpaired = onUnpaired
        self.onWaitingForPairing = onWaitingForPairing
    }

    var body: some View {
        VStack(spacing: 0) {
            // Refused shares wait on the owner's decision, above
            // the one-time push rows; while the token is rejected
            // nothing but pairing again can work, and the row's
            // Dismiss must not destroy shares meanwhile.
            if !connection.isTokenRejected {
                RefusedShareRow(coordinator: shareDrain)
            }
            if push.showsExplanation, activePushAvailability.permitsPrompt {
                PushExplanationRow(
                    onTurnOn: { Task { await requestCurrentPushPermission() } },
                    onDismiss: { push.dismissExplanation() }
                )
            }
            if push.showsPushUnavailable, activePushAvailability == .verified(false) {
                PushUnavailableRow(
                    onDismiss: { push.dismissPushUnavailable() }
                )
            }
            ZStack(alignment: .leading) {
                mainScreen
                drawerLayer
            }
            // Under every sheet, so a sheet's touches never reach the
            // edge pan; top-level screens push no page over it (task 927).
            .gesture(drawerEdgePan)
        }
        .animation(reduceMotion ? nil : .snappy(duration: 0.28), value: isDrawerPresented)
        .modifier(IOSPushHooks(
            push: push,
            onStart: { await runFirstConnect() },
            onDestination: openPushedDestination
        ))
        .onChange(of: scenePhase, initial: true) { previous, phase in
            chatSceneForeground.sceneChanged(isActive: phase == .active)
            reportPresence(foreground: phase == .active)
            if previous != phase && phase == .active {
                retryTailnetOnForeground()
                reloadFeed()
                // The widget counts refresh on the same wake-up
                // (task 456); nothing polls for them.
                if let client = connection.client {
                    Task { await refreshNeedsYou(client: client) }
                }
                // A share kept while away sends now (task 444).
                Task { await shareDrain.drain() }
            }
        }
        // A reconnect hands presence the new client, so the report
        // follows the connection the app actually holds (task 884).
        .onChange(of: connection.client.map(ObjectIdentifier.init)) { _, _ in
            reportPresence(foreground: scenePhase == .active)
        }
        // A current-chat share waits for a chat to open; a sent
        // share refreshes the open chat and the drawer list.
        .onChange(of: chatSession?.openConversationID) { _, id in
            if id != nil { Task { await shareDrain.drain() } }
        }
        .onChange(of: chatSession?.isConnected) { _, connected in
            if connected == true { Task { await shareDrain.drain() } }
        }
        // The widget follows the connection and the open chat's run:
        // out of reach reads as not running, and a run starting or
        // ending republishes the counts (task 456).
        .onChange(of: connection.isConnected) { _, connected in
            if !connected {
                WidgetSnapshotWriter.shared.publish(
                    workingCount: 0,
                    needsYouCount: needsYou?.count ?? 0,
                    engineRunning: false
                )
            }
        }
        .onChange(of: chatSession?.runningRunID) { _, _ in
            if let client = connection.client {
                Task { await publishWidgetSnapshot(client: client) }
            }
        }
        .onChange(of: shareDrain.sentRevision) { _, _ in
            chatSession?.refreshOpenChat()
            Task { await reloadDrawerIfOpen() }
        }
        .onChange(of: activePushAvailability) { _, availability in
            guard let client = connection.client else { return }
            push.updatePushAvailability(availability, client: client)
        }
        .onAppear(perform: updatePushVisibleChat)
        .onChange(of: visibleChatID) { _, _ in updatePushVisibleChat() }
        .modifier(IOSDiagnosticsHooks(selection: selection))
        .maxDeepLinkHandler(handleDeepLink)
        .onChange(of: chatSession.map { ObjectIdentifier($0) }) { _, _ in
            flushPendingSessionLinks()
        }
        .modifier(IOSRootSheets(
            connection: connection,
            chatSession: chatSession,
            profileSheetSegment: $profileSheetSegment,
            profileSoulFile: $profileSoulFile,
            profileReportSelection: $profileReportSelection,
            isSettingsPresented: $isSettingsPresented,
            onOpenConversation: { openConversation($0, libraryTarget: $1) },
            onUnpaired: { Task { await leavePairing() } },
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
        .sheet(isPresented: ownerNotesPresented) {
            if let ownerNotes { OwnerNotesSheet(session: ownerNotes) }
        }
        .sheet(isPresented: $isNeedsYouPresented) {
            if let needsYou, let client = connection.client {
                NeedsYouSheet(model: needsYou, client: client)
            }
        }
        .sheet(item: reportCenter.presentationBinding) { reportSheet($0) }
        .environment(toastAnchor)
        .reportToast(reportCenter.toast, anchor: toastAnchor)
        .modifier(
            IOSHandoffPublisher(
                handoff: handoff,
                selection: selection,
                conversationID: chatSession?.openConversationID
            )
        )
        // A continuation the owner picks on the Mac, or on this iPhone's own
        // offer coming back: both carry the same route.
        .onContinueUserActivity(MaxHandoffActivity.chat) { continueHandoff($0) }
        .onContinueUserActivity(MaxHandoffActivity.screen) { continueHandoff($0) }
    }

    /// The live screen. While the drawer is open it slides right and takes rounded corners.
    /// It is never clipped, so the tab bar keeps its full height, and opening the drawer changes
    /// only its offset and corners: the one tab view stays, never rebuilt or cross-faded.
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
            .environment(\.maxIsBehindDrawer, isDrawerVisible)
            .offset(x: mainScreenOffset)
            .allowsHitTesting(!isDrawerPresented)
            .accessibilityHidden(isDrawerPresented)
    }

    /// The scrim, the live screen's corners and the drawer, in that order. While the drawer is
    /// open the layer is modal for VoiceOver, so the scrim's "Close the menu" element and the
    /// drawer are all it reaches (task 301). While it is closed the layer holds only the corners
    /// and is out of the accessibility tree, so it never stands between an accessibility hit
    /// test and the live screen under it.
    private var drawerLayer: some View {
        ZStack(alignment: .leading) {
            if isDrawerVisible {
                drawerScrim
            }
            MainScreenCorners(isOpen: isDrawerVisible, offset: mainScreenOffset)
            if isDrawerVisible {
                drawer(width: DrawerLayout.drawerWidth(containerWidth: containerWidth))
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(DrawerLayout.drawerLayerTraits(isDrawerOpen: isDrawerPresented))
        .accessibilityHidden(DrawerLayout.drawerLayerIsHidden(isDrawerOpen: isDrawerPresented))
        .accessibilityAction(.escape) { closeDrawer() } // VoiceOver's escape
    }

    /// Presented, or being dragged out or back by the edge pan.
    var isDrawerVisible: Bool { isDrawerPresented || drawerDragOffset != nil }

    /// How far the live screen slides right: the drawer's width while
    /// open, and where the finger has dragged it meanwhile.
    var mainScreenOffset: CGFloat {
        drawerDragOffset
            ?? (isDrawerPresented ? DrawerLayout.mainScreenOffset(containerWidth: containerWidth) : 0)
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

    /// The tab's icon, read by VoiceOver as its title: the icon image is
    /// decorative by default, so the tab item takes a labelled one.
    private func tabLabel(for destination: Destination) -> some View {
        destination.icon.image(label: Text(destination.title))
            .accessibilityLabel(destination.title)
    }

    private func screen(for destination: Destination) -> some View {
        NavigationStack {
            content(for: destination)
                .mainScreenChrome(
                    chatSession: chatSession,
                    isConnected: connection.isConnected,
                    contextIcon: .more,
                    contextLabel: String(localized: "Open the profile"),
                    sharesChat: destination == .chat,
                    onMenu: openDrawer,
                    onContext: profileOpener,
                    onEditName: nameEditorOpener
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
                ChatScreen(session: chatSession, mascotPlacement: .emptyChat)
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
                FeedScreen(session: feedSession, onOpenConversation: { openConversation($0, runID: $1) })
            } else {
                unavailableView
            }
        case .ideas:
            if let ideasSession {
                IdeasScreen(session: ideasSession, onCompose: composeInChat, onStart: composeInNewChat)
            } else {
                unavailableView
            }
        case .goals:
            if let goalsSession {
                MaxKit.GoalsScreen(session: goalsSession, onCompose: composeInChat)
            } else {
                unavailableView
            }
        }
    }

    private func openProfile() {
        profileSoulFile = nil
        presentProfile(segment: .activity)
    }

    /// What the avatar menu's "Soul and Memory" does: open the profile on
    /// Soul and Memory, where who Max is is edited, or nothing while
    /// there is no live connection for it to show.
    private var nameEditorOpener: (() -> Void)? {
        guard connection.isConnected else { return nil }
        return {
            profileSoulFile = nil
            profileSheetSegment = .soulAndMemory
        }
    }


    /// Opens the screen a tapped push asked for: an approval opens the
    /// profile sheet on Approvals, a finished run its chat (and a new Feed
    /// row, so Feed reloads behind it), a blocked or failed run the profile
    /// sheet on Activity, a schedule that switched itself off the
    /// profile sheet on Schedules, and a SOUL change the profile sheet
    /// on Soul and Memory, which reloads SOUL.md and opens it in the shared
    /// viewer. A notice that a 426 refused the owner's answer opens Approvals
    /// through the version gate, as `handleUpdateNoticeTap()` carries out,
    /// and so does any Approvals tap while the update screen is up (task 532).
    private func openPushedDestination(_ destination: PushDestination) {
        closeDrawer()
        // A SOUL change is one tap's request: another destination drops it.
        profileSoulFile = nil
        switch pushDestinationOnScreen(destination, isUpdateScreenShowing: isUpdateScreenShowing) {
        case .approvals:
            presentProfile(segment: .approvals)
        case .conversation(let id, let runID):
            isSettingsPresented = false
            profileSheetSegment = nil
            pendingProfileSegment = nil
            openConversation(id, runID: runID)
            reloadFeed()
        case .activity:
            presentProfile(segment: .activity)
        case .schedules:
            presentProfile(segment: .schedules)
        case .ideas:
            isSettingsPresented = false
            profileSheetSegment = nil
            pendingProfileSegment = nil
            handleDeepLink(.show(.ideas))
        case .soulAndMemory(let file):
            profileSoulFile = file
            presentProfile(segment: .soulAndMemory)
        case .approvalsAfterVersionGate:
            isSettingsPresented = false
            handleUpdateNoticeTap()
        }
    }

    /// Hands the presence reporter the current client and whether
    /// the scene is active (task 884).
    private func reportPresence(foreground: Bool) {
        let client = connection.client
        Task { await presenceReporter.update(client: client, foreground: foreground) }
    }

    /// Fetches the Feed now, past its freshness window: its screen loads
    /// only when it appears and its last load is stale, and finished work
    /// arrives while the app is away or behind a push.
    private func reloadFeed() {
        guard let feedSession else { return }
        Task { await feedSession.load() }
    }

    /// Opens what the Mac handed over: the chat it names, or the screen it
    /// names. Activity and Schedules have no tab on the phone, so they open
    /// the profile sheet on that segment, as a tapped push does.
    private func continueHandoff(_ activity: NSUserActivity) {
        guard let route = activity.maxHandoffRoute else { return }
        let open = handoffOpen(for: route)
        switch open.screen {
        case .activity:
            openPushedDestination(.activity)
        case .schedules:
            openPushedDestination(.schedules)
        case .chat, .feed, .ideas, .goals:
            guard let destination = Destination(rawValue: open.screen.rawValue) else { return }
            selection = destination
            if let conversationID = open.conversationID {
                openConversation(conversationID)
            }
        }
    }

    /// The chat on screen, for push presentation (task 229): the open
    /// conversation while the Chat tab shows it and no sheet covers it.
    private var visibleChatID: String? {
        guard selection == .chat, profileSheetSegment == nil,
            !isSettingsPresented, !isDrawerPresented
        else { return nil }
        return chatSession?.openConversationID
    }

    /// Keeps the push registrar's visible chat and refresh current, so
    /// a finished-run push about the open chat refreshes it instead of
    /// bannering over it.
    private func updatePushVisibleChat() {
        push.visibleConversationID = visibleChatID
        let session = chatSession
        push.onRefreshOpenChat = { session?.refreshOpenChat() }
    }

    /// Opens one conversation in the Chat tab, from a feed row, an
    /// accepted chat idea or a finished run's push.
    private func openConversation(
        _ id: String, runID: String? = nil, libraryTarget: LibraryChatTarget? = nil
    ) {
        selection = .chat
        Task {
            await chatSession?.open(
                conversationID: id, scrollToRunID: runID, libraryTarget: libraryTarget
            )
        }
    }

    /// Switches to the chat with `text` in the composer for the owner to
    /// edit and send, from a tapped idea.
    private func composeInChat(_ text: String) {
        closeDrawer()
        selection = .chat
        chatSession?.insertIntoComposer(text)
    }
}

#Preview {
    IOSRootView(
        connection: .constant(.unavailable("Pair this iPhone with Max on your Mac.", nil)),
        sessions: .constant(.none),
        onUnpaired: {},
        onWaitingForPairing: { _ in },
        push: PushRegistrar(defaults: .standard),
        shareDrain: ShareDrainCoordinator(inbox: nil)
    )
}
