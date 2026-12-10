import MaxKit
import SwiftUI

/// The five icon-only tabs from `docs/design.md`, with the drawer, the profile and settings.
///
/// Chat and Goals run the shared MaxKit screens on the connection's client;
/// without a connection they show why. Feed, Ideas and Library still show
/// sample content until the owner decides what they hold.
struct IOSRootView: View {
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

    private let connection: IOSConnection
    @State private var chatSession: ChatSession?
    @State private var goalsSession: GoalsSession?
    @State private var selection: Destination = .chat
    @State private var isDrawerPresented = false
    @State private var isProfilePresented = false
    @State private var isSettingsPresented = false

    init() {
        self.init(connection: IOSConnection.connect())
    }

    init(connection: IOSConnection) {
        self.connection = connection
        if case .connected(let client) = connection {
            _chatSession = State(initialValue: ChatSession(
                client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory()
            ))
            _goalsSession = State(initialValue: GoalsSession(client: client))
        } else {
            _chatSession = State(initialValue: nil)
            _goalsSession = State(initialValue: nil)
        }
    }

    /// The chat session's live state, sleeping without a connection.
    private var avatarState: AvatarState {
        chatSession?.avatarState ?? .sleeping
    }

    var body: some View {
        TabView(selection: $selection) {
            ForEach(Destination.allCases) { destination in
                screen(for: destination)
                    .tag(destination)
                    .tabItem {
                        destination.icon.image
                        Text(destination.title)
                    }
            }
        }
        .tint(MaxTheme.ColorToken.textPrimary.color)
        .task { await chatSession?.start() }
        .sheet(isPresented: $isDrawerPresented) {
            DrawerView(
                onClose: { isDrawerPresented = false },
                onSettings: {
                    isDrawerPresented = false
                    isSettingsPresented = true
                },
                onNewChat: {
                    isDrawerPresented = false
                    selection = .chat
                }
            )
            .presentationDetents([.large])
        }
        .sheet(isPresented: $isProfilePresented) {
            ProfileSheet(avatarState: avatarState, connection: connection)
                .presentationDetents([.large])
        }
        .sheet(isPresented: $isSettingsPresented) {
            SettingsSheet()
                .presentationDetents([.large])
        }
    }

    @ViewBuilder
    private func screen(for destination: Destination) -> some View {
        switch destination {
        case .chat:
            ScreenColumnChrome(
                avatarState: avatarState,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: openDrawer,
                onContext: openProfile
            ) {
                if let chatSession {
                    ChatScreen(session: chatSession)
                } else {
                    IOSUnavailableView(reason: connection.unavailableReason ?? "")
                }
            }
        case .feed:
            FeedScreen(
                title: "Feed",
                sections: SampleData.feedSections,
                avatarState: avatarState,
                onMenu: openDrawer,
                onContext: openProfile
            )
        case .ideas:
            FeedScreen(
                title: "Ideas",
                sections: SampleData.ideaSections,
                avatarState: avatarState,
                onMenu: openDrawer,
                onContext: openProfile
            )
        case .goals:
            ScreenColumnChrome(
                avatarState: avatarState,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: openDrawer,
                onContext: openProfile
            ) {
                if let goalsSession {
                    MaxKit.GoalsScreen(session: goalsSession)
                } else {
                    IOSUnavailableView(reason: connection.unavailableReason ?? "")
                }
            }
        case .library:
            LibraryScreen(avatarState: avatarState, onMenu: openDrawer, onContext: openProfile)
        }
    }

    private func openDrawer() {
        isDrawerPresented = true
    }

    private func openProfile() {
        isProfilePresented = true
    }
}

#Preview {
    IOSRootView(connection: .unavailable("Pair this iPhone with Max on your Mac."))
}
