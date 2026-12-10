import MaxKit
import SwiftUI

/// The five icon-only tabs from `docs/design.md`.
///
/// Every tab is a placeholder until the screens and the API client land; chat shows the avatar.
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

    var body: some View {
        TabView(selection: $selection) {
            ForEach(Destination.allCases) { destination in
                content(for: destination)
                    .tag(destination)
                    .tabItem {
                        destination.icon.image
                        Text(destination.title)
                    }
            }
        }
        .tint(MaxTheme.ColorToken.textPrimary.color)
    }

    @ViewBuilder
    private func content(for destination: Destination) -> some View {
        if destination == .chat {
            VStack {
                AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
                    .padding(.top, 8)
                Spacer()
            }
            .frame(maxWidth: .infinity)
            .background(MaxTheme.ColorToken.background.color)
        } else {
            Color.clear
        }
    }
}

#Preview {
    IOSRootView()
}
