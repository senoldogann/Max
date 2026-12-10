import MaxKit
import SwiftUI

/// `NavigationSplitView` with the five destinations in the sidebar and the chat in the detail column.
struct MacRootView: View {
    enum Destination: String, CaseIterable, Identifiable {
        case chat
        case feed
        case ideas
        case goals
        case library

        var id: String { rawValue }

        var title: String {
            switch self {
            case .chat: return "Chat"
            case .feed: return "Feed"
            case .ideas: return "Ideas"
            case .goals: return "Goals"
            case .library: return "Library"
            }
        }

        var icon: MaxIcon {
            switch self {
            case .chat: return .chat
            case .feed: return .feed
            case .ideas: return .ideas
            case .goals: return .goals
            case .library: return .library
            }
        }
    }

    @State private var selection: Destination? = .chat
    @State private var connection = MacConnection.connect()
    @State private var showLive = false

    var body: some View {
        NavigationSplitView {
            List(Destination.allCases, selection: $selection) { destination in
                Label {
                    Text(destination.title)
                } icon: {
                    destination.icon.image
                }
                .tag(destination)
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
        .task { await connection.session?.start() }
    }

    private var avatarState: AvatarState {
        connection.session?.avatarState ?? .sleeping
    }

    @ViewBuilder
    private var detail: some View {
        switch (selection, connection) {
        case (.chat, .ready(let session, let live)):
            ChatScreen(session: session)
                .toolbar {
                    Button("Reconnect", systemImage: "arrow.clockwise") {
                        Task { await session.start() }
                    }
                    .disabled(session.transcript.isRunning)
                    Button("Live view", systemImage: "sidebar.trailing") {
                        showLive.toggle()
                    }
                }
                .inspector(isPresented: $showLive) {
                    LiveBrowserView(model: live)
                        .padding(MaxTheme.Spacing.screenMargin)
                        .inspectorColumnWidth(min: 280, ideal: 360)
                }
        case (.chat, .unavailable(let reason)):
            ContentUnavailableView(
                "Max is not running",
                systemImage: "bolt.horizontal.circle",
                description: Text("Start maxd, then reopen Max.\n\(reason)")
            )
        default:
            ContentUnavailableView(
                "Coming soon",
                systemImage: "hammer",
                description: Text("This section lands after the chat.")
            )
        }
    }
}

/// The local maxd the Mac app talks to, or why it cannot.
enum MacConnection {
    case ready(ChatSession, LiveViewModel)
    case unavailable(String)

    /// maxd listens on loopback only; the app reads the device token maxd writes for it.
    static let engineURL = URL(string: "http://127.0.0.1:8770")

    @MainActor
    static func connect() -> MacConnection {
        guard let engineURL else { preconditionFailure("the engine URL literal is invalid") }
        guard let liveBaseURL = webSocketBaseURL(from: engineURL) else {
            preconditionFailure("the engine URL literal is invalid")
        }
        do {
            let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
            let client = MaxClient(baseURL: engineURL, deviceToken: token, session: .shared)
            let live = LiveViewModel(
                client: LiveClient(session: .shared),
                baseURL: liveBaseURL,
                token: token
            )
            return .ready(ChatSession(client: client), live)
        } catch {
            return .unavailable(error.localizedDescription)
        }
    }

    var session: ChatSession? {
        if case .ready(let session, _) = self { return session }
        return nil
    }

    /// The live view uses the same host as the REST API, over a WebSocket.
    private static func webSocketBaseURL(from httpURL: URL) -> URL? {
        var components = URLComponents(url: httpURL, resolvingAgainstBaseURL: false)
        components?.scheme = components?.scheme == "https" ? "wss" : "ws"
        return components?.url
    }
}

#Preview {
    MacRootView()
}
