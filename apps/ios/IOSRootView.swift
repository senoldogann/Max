import MaxKit
import SwiftUI

/// The five icon-only tabs from `docs/design.md`.
///
/// Every tab is an empty placeholder until the screens and the API client land.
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

    var body: some View {
        TabView(selection: $selection) {
            ForEach(Destination.allCases) { destination in
                Color.clear
                    .tag(destination)
                    .tabItem {
                        destination.icon.image
                        Text(destination.title)
                    }
            }
        }
        .tint(MaxTheme.ColorToken.textPrimary.color)
    }
}

#Preview {
    IOSRootView()
}
