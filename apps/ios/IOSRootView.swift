import MaxKit
import SwiftUI

/// The five icon-only tabs from `docs/design.md`, with the drawer, the profile and settings.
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

    @State private var selection: Destination = .chat
    /// Sleeping until the iOS app has a client that feeds `resolveAvatarState(_:)` a live snapshot.
    @State private var avatarState: AvatarState = .sleeping
    @State private var isDrawerPresented = false
    @State private var isProfilePresented = false
    @State private var isSettingsPresented = false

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
            ProfileSheet(avatarState: avatarState)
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
            // The chat transcript and composer come with the iOS API client; MaxKit has the components.
            ScreenChrome(
                avatarState: avatarState,
                contextIcon: .more,
                contextLabel: "Open the profile",
                onMenu: openDrawer,
                onContext: openProfile
            ) {
                EmptyView()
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
            GoalsScreen(avatarState: avatarState, onMenu: openDrawer, onContext: openProfile)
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
    IOSRootView()
}
