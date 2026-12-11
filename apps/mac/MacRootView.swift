import MaxKit
import SwiftUI

/// `NavigationSplitView` with the destinations in the sidebar and the chat in the detail column.
struct MacRootView: View {
    @State private var selection: Destination? = .chat
    @State private var connection: MacConnection = .unavailable(String(localized: "Starting Max…"))
    /// Guards `connect()` against a second run while one is in flight.
    @State private var isConnecting = false
    @State private var activitySession: ActivitySession?
    @State private var feedSession: FeedSession?
    @State private var ideasSession: IdeasSession?
    @State private var schedulesSession: SchedulesSession?
    @State private var approvalsSession: ApprovalsSession?
    /// The approval an activity row asked the panel to open on, so its row
    /// scrolls into view and stands out; nil for a plain open.
    @State private var highlightedApprovalID: String?
    /// Owned by the app; polls for pending approvals and posts the waiting
    /// notification. The root only hears its clicks and decisions.
    let approvalNotifier: ApprovalNotifier
    /// The sidebar's side chats; nil while offline, which hides the section.
    @State private var sideChatList: SideChatList?
    @State private var chatSearchText = ""
    /// A retry from a stopped screen is in flight; its buttons are disabled.
    @State private var isRetrying = false
    /// Owned by the app, so the menu bar item can open the inspector too.
    @Binding var showInspector: Bool
    @Binding var inspectorPanel: InspectorPanel
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                Section {
                    ForEach(Destination.allCases) { destination in
                        Label {
                            Text(destination.title)
                        } icon: {
                            destination.icon.image
                        }
                        .tag(destination)
                    }
                }
                if let sideChatList {
                    Section {
                        MacSidebarChats(
                            list: sideChatList,
                            searchText: $chatSearchText,
                            onOpen: openSideChat,
                            onRename: renameSideChat
                        )
                    } header: {
                        Text("Chats")
                    }
                }
            }
            .safeAreaInset(edge: .top) {
                VStack(spacing: 6) {
                    AvatarView(state: avatarState, size: appearance.tokens.avatarDiameter,
                               background: appearance.tokens.avatarBackground.map { Color(pair: $0) }) { state in
                        connection.session?.reactionFinished(state)
                    }
                    if let statusLine {
                        MaxTheme.verbatim(
                            statusLine.text, style: .caption,
                            color: statusLine.needsApproval ? AvatarState.askRisky.accent : .textSecondary
                        )
                        .lineLimit(1)
                    }
                }
                .padding(.vertical, 12)
            }
            // Side chats scroll under the avatar; the soft edge fades them instead of
            // cutting them off.
            .scrollEdgeEffectStyle(.soft, for: .top)
            .navigationSplitViewColumnWidth(min: 220, ideal: 240)
        } detail: {
            detail
                .background(MaxTheme.ColorToken.background.color)
        }
        .toolbar {
            if sideChatList != nil {
                Button {
                    startNewChat()
                } label: {
                    Label {
                        Text("New chat")
                    } icon: {
                        MaxIcon.squarePen.image
                    }
                }
                .keyboardShortcut("n", modifiers: .command)
                .help("New chat")
                .accessibilityLabel("New chat")
            }
        }
        .task { await connect() }
        .onAppear {
            Task { await reloadSideChats() }
            if approvalNotifier.consumeOpenRequest() {
                openApprovalsPanel(approvalID: nil)
            }
        }
        .modifier(MacScreenDiagnostics(selection: selection))
        .onChange(of: approvalNotifier.openRequestCount) { _, _ in
            _ = approvalNotifier.consumeOpenRequest()
            openApprovalsPanel(approvalID: nil)
        }
        .onChange(of: approvalNotifier.decisionCount) { _, _ in
            Task { await approvalsSession?.load() }
        }
        .onChange(of: connection.session?.transcript.isRunning) { wasRunning, isRunning in
            // A send finished (or its chat was left): titles and previews moved.
            if wasRunning == true && isRunning == false {
                Task { await reloadSideChats() }
            }
        }
    }

    /// Reloads the sidebar's chats for the chat that is open now, keeping the
    /// search text. A no-op while offline, when there is no list.
    private func reloadSideChats() async {
        await sideChatList?.load(
            openConversationID: connection.session?.openConversationID,
            query: chatSearchText
        )
    }

    /// Opens one side chat in the Chat destination, then reloads so the list
    /// drops it and takes back the chat it replaced.
    private func openSideChat(_ id: String) {
        selection = .chat
        Task {
            await connection.session?.open(conversationID: id)
            await reloadSideChats()
        }
    }

    /// Starts a new chat in the Chat destination and refreshes the list, so
    /// the chat it replaced shows up there once it has a message.
    private func startNewChat() {
        selection = .chat
        connection.session?.startNewConversation()
        Task {
            await reloadSideChats()
        }
    }

    /// Renames one side chat. `SideChatList.rename` reloads the list itself,
    /// and keeps its failure visible, so there is no second reload here.
    private func renameSideChat(id: String, title: String) {
        Task { await sideChatList?.rename(id: id, title: title) }
    }

    private var avatarState: AvatarState {
        connection.session?.avatarState ?? .sleeping
    }

    /// The chat run's status line, under the sidebar avatar for now: the Mac
    /// redesign will place it for good once the owner approves it.
    private var statusLine: ChatStatusLine? {
        guard let session = connection.session else { return nil }
        return chatStatusLine(for: session.transcript, locale: .current)
    }

    /// Opens maxd, checks its API version, and starts the chat only when they agree.
    ///
    /// A second call while one is in flight is a no-op. The draft the chat
    /// being replaced was holding survives the reconnect: it is read after
    /// the new connect, so text typed while maxd was coming back is kept too.
    private func connect() async {
        guard !isConnecting else { return }
        isConnecting = true
        defer { isConnecting = false }
        let next = await MacConnection.connect()
        if case .ready(_, _, _, _, let client) = next {
            activitySession = ActivitySession(client: client, limit: 50)
            feedSession = FeedSession(client: client, limit: 50)
            ideasSession = IdeasSession(client: client)
            schedulesSession = SchedulesSession(client: client)
            approvalsSession = ApprovalsSession(client: client)
            sideChatList = SideChatList(client: client)
        } else {
            activitySession = nil
            feedSession = nil
            ideasSession = nil
            schedulesSession = nil
            approvalsSession = nil
            sideChatList = nil
        }
        let draft = connection.session?.draft
        let dictated = connection.session?.draftIsDictated == true
        connection.session?.stopWatching()
        connection = next
        // The watch runs whether or not Max is frontmost: its poll is loopback, and the
        // scene phase here reads background even with the window on screen.
        await next.session?.start()
        if let draft, !draft.isEmpty {
            next.session?.restoreDraft(draft, dictated: dictated)
        }
        await reloadSideChats()
    }

    /// Runs the launch check again from a stopped screen; a second click during
    /// a retry does nothing.
    private func retry() {
        guard !isRetrying else { return }
        isRetrying = true
        Task {
            await connect()
            isRetrying = false
        }
    }

    @ViewBuilder
    private var detail: some View {
        switch (selection, connection) {
        case (.activity, .ready(_, _, _, _, _)):
            activityColumn
        case (.feed, .ready(_, _, _, _, _)):
            feedColumn
        case (.ideas, .ready(_, _, _, _, _)):
            ideasColumn
        case (.chat, .ready(let session, let live, let desktop, _, let client)):
            ChatScreen(session: session)
                .onChange(of: session.connectionState) { _, state in
                    switch state {
                    case .lost:
                        switchToOffline(session: session)
                    case .staleToken:
                        Task { await connect() }
                    case .live:
                        break
                    }
                }
                .toolbar {
                    Button("Reconnect", systemImage: "arrow.clockwise") {
                        Task { await connect() }
                    }
                    .disabled(session.transcript.isRunning)
                    Button("Live view", systemImage: "sidebar.trailing") {
                        toggleInspector(.live)
                    }
                    Button("Soul and Memory", systemImage: "doc.text") {
                        toggleInspector(.memory)
                    }
                    Button {
                        toggleInspector(.approvals)
                    } label: {
                        Label {
                            Text("Approvals")
                        } icon: {
                            MaxIcon.shieldCheck.image
                        }
                    }
                    .help("Approvals")
                    .accessibilityLabel("Approvals")
                }
                .inspector(isPresented: $showInspector) {
                    Group {
                        switch inspectorPanel {
                        case .live:
                            // A hidden inspector keeps its content alive, so the panel
                            // exists only while shown: closing must stop both streams.
                            if showInspector {
                                LivePanelView(browser: live, desktop: desktop, choice: .browser)
                                    .padding(MaxTheme.Spacing.screenMargin)
                            }
                        case .memory:
                            MemoryInspector(client: client)
                        case .approvals:
                            if let approvalsSession {
                                ApprovalsInspector(
                                    session: approvalsSession,
                                    chatSession: session,
                                    highlightedApprovalID: highlightedApprovalID
                                )
                            } else {
                                ProgressView()
                                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                            }
                        }
                    }
                    .inspectorColumnWidth(min: 280, ideal: 360)
                }
        case (.goals, .ready(_, _, _, let goals, _)):
            GoalsScreen(session: goals)
        case (.schedules, .ready(_, _, _, _, _)):
            schedulesColumn
        case (.chat, .offline(let session, _)):
            offlineChat(session: session)
        case (_, .needsUpdate(let update)):
            MacUpdateScreen(update: update, isRetrying: isRetrying, onTryAgain: retry)
        case (_, .unavailable(let reason)), (_, .offline(_, let reason)):
            MacNotRunningScreen(reason: reason, isRetrying: isRetrying, onTryAgain: retry)
        default:
            // No destination is selected; every listed destination is built.
            Color.clear
        }
    }

    /// The chat on its cached history. A retry that reaches maxd turns the
    /// session live; the root then reconnects fully so Goals and Live come back.
    private func offlineChat(session: ChatSession) -> some View {
        ChatScreen(session: session)
            // Without the live chat's inspector, the window toolbar draws an
            // opaque background with a hairline under it; hide it to match.
            .toolbarBackgroundVisibility(.hidden, for: .windowToolbar)
            .toolbar {
                Button("Reconnect", systemImage: "arrow.clockwise") {
                    Task { await connect() }
                }
            }
            .onChange(of: session.isConnected) { _, connected in
                if connected { Task { await connect() } }
            }
            .onChange(of: session.connectionState) { _, state in
                if state == .staleToken { Task { await connect() } }
            }
    }

    /// Moves a live chat that lost maxd to the offline state: the other
    /// destinations show why they have nothing, and the chat keeps its
    /// session, so the draft and the transcript survive the move.
    private func switchToOffline(session: ChatSession) {
        activitySession = nil
        feedSession = nil
        ideasSession = nil
        schedulesSession = nil
        approvalsSession = nil
        sideChatList = nil
        connection = .offline(session, session.lastConnectionError ?? "")
    }

    /// A waiting-notification click: the chat, with the Approvals panel open.
    /// With an approval id, from an activity row, the panel opens on that row.
    private func openApprovalsPanel(approvalID: String?) {
        highlightedApprovalID = approvalID
        selection = .chat
        inspectorPanel = .approvals
        showInspector = true
    }

    /// An activity row waiting on an approval: the Approvals panel, opened on it.
    private func openApprovalFromActivity(_ id: String) {
        openApprovalsPanel(approvalID: id)
    }

    private func toggleInspector(_ panel: InspectorPanel) {
        if showInspector && inspectorPanel == panel {
            showInspector = false
        } else {
            inspectorPanel = panel
            showInspector = true
        }
    }

    /// The schedules screen, or a short wait while its session is made.
    ///
    /// The design lists Schedules among the inspector segments; it is a
    /// sidebar destination for now, because its rows and create sheet need
    /// more width than the chat inspector gives.
    @ViewBuilder
    private var schedulesColumn: some View {
        if let schedulesSession {
            SchedulesScreen(session: schedulesSession)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The activity screen, or a short wait while its session is made.
    @ViewBuilder
    private var activityColumn: some View {
        if let activitySession {
            ActivityScreen(
                session: activitySession,
                onOpenApproval: openApprovalFromActivity,
                onOpenConversation: openSideChat
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The feed screen, or a short wait while its session is made.
    @ViewBuilder
    private var feedColumn: some View {
        if let feedSession {
            MacFeedScreen(session: feedSession, onOpenConversation: openSideChat)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The ideas screen, or a short wait while its session is made.
    @ViewBuilder
    private var ideasColumn: some View {
        if let ideasSession {
            MacIdeasScreen(
                session: ideasSession,
                onOpenConversation: openSideChat,
                onOpenSchedules: { selection = .schedules }
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

#Preview {
    MacRootView(
        approvalNotifier: ApprovalNotifier(),
        showInspector: .constant(false),
        inspectorPanel: .constant(.live)
    )
}
