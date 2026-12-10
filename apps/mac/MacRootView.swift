import MaxKit
import SwiftUI

/// `NavigationSplitView` with the five destinations in the sidebar and an empty chat placeholder.
///
/// The chat column and the inspector from `docs/design.md` land with the API client.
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
    /// Sleeping until the API client feeds `resolveAvatarState(_:)` a live snapshot.
    @State private var avatarState: AvatarState = .sleeping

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
                AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
                    .padding(.vertical, 12)
            }
            .navigationSplitViewColumnWidth(min: 220, ideal: 240)
        } detail: {
            ContentUnavailableView(
                "No conversation yet",
                systemImage: "bubble.left.and.bubble.right",
                description: Text("The chat screen lands with the API client.")
            )
            .background(MaxTheme.ColorToken.background.color)
        }
    }
}

#Preview {
    MacRootView()
}
