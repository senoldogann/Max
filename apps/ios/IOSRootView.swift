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
    /// Sleeping until the API client feeds `resolveAvatarState(_:)` a live snapshot.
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
                }
            )
            .presentationDetents([.large])
        }
        .sheet(isPresented: $isProfilePresented) {
            ProfileSheet()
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
            // MaxKit's ChatScreen needs a live ChatSession, which lands with the API client.
            // Until then the tab keeps main's animated avatar, inside the same chrome.
            ScreenChrome(
                contextLabel: "Open the profile",
                onMenu: { isDrawerPresented = true },
                onContext: { isProfilePresented = true }
            ) {
                AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
                    .frame(maxWidth: .infinity)
                    .padding(.top, 8)
                MaxTheme.text("Chat", style: .screenTitle)
                MaxTheme.text("The conversation lands with the API client.", style: .rowSubtitle)
            }
        case .feed:
            FeedScreen(
                onMenu: { isDrawerPresented = true },
                onContext: { isProfilePresented = true }
            )
        case .ideas:
            FeedScreen(
                onMenu: { isDrawerPresented = true },
                onContext: { isProfilePresented = true }
            )
        case .goals:
            GoalsScreen(
                onMenu: { isDrawerPresented = true },
                onContext: { isProfilePresented = true }
            )
        case .library:
            LibraryScreen(
                onMenu: { isDrawerPresented = true },
                onContext: { isProfilePresented = true }
            )
        }
    }
}

#Preview {
    IOSRootView()
}
