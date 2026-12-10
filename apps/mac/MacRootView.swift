import MaxKit
import SwiftUI

/// Which panel the inspector shows; the app owns the choice so the menu bar item can set it.
enum InspectorPanel: Equatable {
    case live
    case memory
}

/// `NavigationSplitView` with the destinations in the sidebar and the chat in the detail column.
struct MacRootView: View {
    enum Destination: String, CaseIterable, Identifiable {
        case chat
        case activity
        case feed
        case ideas
        case goals
        case schedules
        case library

        var id: String { rawValue }

        var title: String {
            switch self {
            case .chat: return String(localized: "Chat")
            case .activity: return String(localized: "Activity")
            case .feed: return String(localized: "Feed")
            case .ideas: return String(localized: "Ideas")
            case .goals: return String(localized: "Goals")
            case .schedules: return String(localized: "Schedules")
            case .library: return String(localized: "Library")
            }
        }

        var icon: MaxIcon {
            switch self {
            case .chat: return .chat
            case .activity: return .list
            case .feed: return .feed
            case .ideas: return .ideas
            case .goals: return .goals
            case .schedules: return .clockThree
            case .library: return .library
            }
        }
    }

    @State private var selection: Destination? = .chat
    @State private var connection: MacConnection = .unavailable(String(localized: "Starting Max…"))
    @State private var activitySession: ActivitySession?
    @State private var schedulesSession: SchedulesSession?
    /// The sidebar's side chats; nil while offline, which hides the section.
    @State private var sideChatList: SideChatList?
    @State private var chatSearchText = ""
    /// Owned by the app, so the menu bar item can open the inspector too.
    @Binding var showInspector: Bool
    @Binding var inspectorPanel: InspectorPanel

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
                AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { state in
                    connection.session?.reactionFinished(state)
                }
                .padding(.vertical, 12)
            }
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
    /// the chat it replaced shows up there.
    private func startNewChat() {
        selection = .chat
        Task {
            await connection.session?.startNewConversation()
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

    /// Opens maxd, checks its API version, and starts the chat only when they agree.
    private func connect() async {
        let next = await MacConnection.connect()
        if case .ready(_, _, _, let client) = next {
            activitySession = ActivitySession(client: client, limit: 50)
            schedulesSession = SchedulesSession(client: client)
            sideChatList = SideChatList(client: client)
        } else {
            activitySession = nil
            schedulesSession = nil
            sideChatList = nil
        }
        connection = next
        await next.session?.start()
        await reloadSideChats()
    }

    @ViewBuilder
    private var detail: some View {
        switch (selection, connection) {
        case (.activity, .ready(_, _, _, _)):
            activityColumn
        case (.chat, .ready(let session, let live, _, let client)):
            ChatScreen(session: session)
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
                }
                .inspector(isPresented: $showInspector) {
                    Group {
                        switch inspectorPanel {
                        case .live:
                            LiveBrowserView(model: live)
                                .padding(MaxTheme.Spacing.screenMargin)
                        case .memory:
                            MemoryInspector(client: client)
                        }
                    }
                    .inspectorColumnWidth(min: 280, ideal: 360)
                }
        case (.goals, .ready(_, _, let goals, _)):
            GoalsScreen(session: goals)
        case (.schedules, .ready(_, _, _, _)):
            schedulesColumn
        case (.chat, .offline(let session, _)):
            offlineChat(session: session)
        case (_, .needsUpdate(let message)):
            ContentUnavailableView(
                "Update Max",
                systemImage: "arrow.down.circle",
                description: Text(message)
            )
        case (_, .unavailable(let reason)), (_, .offline(_, let reason)):
            unavailableView(reason: reason)
        default:
            ContentUnavailableView(
                "Coming soon",
                systemImage: "hammer",
                description: Text("This section lands after the chat.")
            )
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
    }

    /// The "Max is not running" view, with why there is no connection.
    private func unavailableView(reason: String) -> some View {
        ContentUnavailableView(
            "Max is not running",
            systemImage: "bolt.horizontal.circle",
            description: Text("Start maxd, then reopen Max.\n\(reason)")
        )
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
            ActivityScreen(session: activitySession)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

/// The local maxd the Mac app talks to, or why it cannot.
enum MacConnection {
    case ready(ChatSession, LiveViewModel, GoalsSession, MaxClient)
    /// maxd did not answer, but the chat can still open on its cached history.
    case offline(ChatSession, String)
    /// The engine's API version does not match this app; the message says which side to update.
    case needsUpdate(String)
    case unavailable(String)

    /// maxd listens on loopback only; the app reads the device token maxd writes for it.
    static let engineURL = URL(string: "http://127.0.0.1:8770")

    /// Reads the device token, then checks the engine's API version before the chat opens.
    /// A connection failure still opens the chat, on its cached history.
    @MainActor
    static func connect() async -> MacConnection {
        guard let engineURL else { preconditionFailure("the engine URL literal is invalid") }
        guard let liveBaseURL = liveWebSocketBaseURL(from: engineURL) else {
            preconditionFailure("the engine URL literal is invalid")
        }
        do {
            let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
            let client = MaxClient(baseURL: engineURL, deviceToken: token, session: .shared)
            return await connect(client: client, token: token, liveBaseURL: liveBaseURL)
        } catch {
            return .unavailable(error.localizedDescription)
        }
    }

    /// Checks the engine's API version. A connection failure opens the chat on
    /// its cached history; any other failure leaves the app unavailable.
    @MainActor
    private static func connect(client: MaxClient, token: String, liveBaseURL: URL) async -> MacConnection {
        let server: VersionOut
        do {
            server = try await client.serverInfo()
        } catch {
            if isConnectionError(error) {
                return .offline(chatSession(client: client), error.localizedDescription)
            }
            return .unavailable(error.localizedDescription)
        }
        switch compatibility(server: server, client: .current) {
        case .ok:
            let live = LiveViewModel(
                client: LiveClient(session: .shared),
                baseURL: liveBaseURL,
                token: token,
                maxWidth: 1280,
                maxHeight: 800
            )
            return .ready(
                chatSession(client: client),
                live,
                GoalsSession(client: client),
                client
            )
        case .updateMac:
            return .needsUpdate(
                String(
                    localized: "Update Max on the Mac. The engine speaks API version \(server.apiVersion); this app speaks \(ClientVersion.current.apiVersion)."
                )
            )
        case .updateApp:
            return .needsUpdate(
                String(
                    localized: "Update this app. This app speaks API version \(ClientVersion.current.apiVersion); the engine speaks \(server.apiVersion)."
                )
            )
        }
    }

    /// The app's chat: replies spoken through the system voice, history cached
    /// in the user's Caches folder.
    @MainActor
    private static func chatSession(client: MaxClient) -> ChatSession {
        ChatSession(client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory())
    }

    var session: ChatSession? {
        switch self {
        case .ready(let session, _, _, _), .offline(let session, _):
            return session
        case .needsUpdate, .unavailable:
            return nil
        }
    }

    var goals: GoalsSession? {
        if case .ready(_, _, let goals, _) = self { return goals }
        return nil
    }
}

#Preview {
    MacRootView(showInspector: .constant(false), inspectorPanel: .constant(.live))
}
