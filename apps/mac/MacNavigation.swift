import MaxKit
import SwiftUI

/// Which panel the inspector shows; the app owns the choice so the menu bar item can set it.
enum InspectorPanel: Equatable {
    case live
    case memory
    case approvals
}

/// The destinations in the sidebar, with the title and icon each row shows.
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

/// The "Max is not running" view, with why there is no connection.
func unavailableView(reason: String) -> some View {
    ContentUnavailableView(
        "Max is not running",
        systemImage: "bolt.horizontal.circle",
        description: Text("Start maxd, then reopen Max.\n\(reason)")
    )
}
