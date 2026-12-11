import MaxKit
import SwiftUI

/// The four icon-only tabs from `docs/design.md`, with the drawer, the profile and settings.
enum Destination: String, CaseIterable, Identifiable {
    case chat
    case feed
    case ideas
    case goals

    var id: String { rawValue }

    var title: String {
        switch self {
        case .chat: return String(localized: "Chat")
        case .feed: return String(localized: "Feed")
        case .ideas: return String(localized: "Ideas")
        case .goals: return String(localized: "Goals")
        }
    }

    var icon: MaxIcon {
        switch self {
        case .chat: return .chat
        case .feed: return .feed
        case .ideas: return .ideas
        case .goals: return .goals
        }
    }

    /// The drawer's row for this destination.
    var drawerTab: DrawerTab {
        DrawerTab(id: rawValue, title: title, icon: icon)
    }
}
