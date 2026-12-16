import MaxKit
import SwiftUI

/// Which panel the inspector shows. The choice is remembered per window
/// (`@SceneStorage` in `MacRootView`); the menu bar asks for the live
/// segment through a request count instead of owning the choice.
/// The cases run in the order of the inspector's segmented bar
/// (`docs/mac-design.md` step 4), which matches the iPhone profile's
/// segments with Schedules folded into Activity's summary.
enum InspectorPanel: String, CaseIterable, Identifiable, Equatable {
    case activity
    case approvals
    case live
    case memory
    case library

    var id: String { rawValue }

    var reportSegment: ReportPanelSegment {
        switch self {
        case .activity: return .activity
        case .approvals: return .approvals
        case .live: return .live
        case .memory: return .identity
        case .library: return .library
        }
    }

    var title: String {
        switch self {
        case .activity: return String(localized: "Activity")
        case .approvals: return String(localized: "Approvals")
        case .live: return String(localized: "Live view")
        case .memory: return String(localized: "Soul and Memory")
        case .library: return String(localized: "Library")
        }
    }

    var icon: MaxIcon {
        switch self {
        case .activity: return .list
        case .approvals: return .shieldCheck
        case .live: return .monitor
        case .memory: return .fingerprint
        case .library: return .library
        }
    }

    /// ⌥⌘1 to ⌥⌘5, in segment order; plain ⌘1 to ⌘6 stay the rail's.
    var shortcut: KeyEquivalent {
        switch self {
        case .activity: return "1"
        case .approvals: return "2"
        case .live: return "3"
        case .memory: return "4"
        case .library: return "5"
        }
    }
}

/// The destinations in the rail, in rail order, with the title and icon
/// each icon shows (`docs/mac-design.md`). Search sits between Chat and
/// Feed in the rail but is an action, not a destination.
enum Destination: String, CaseIterable, Identifiable {
    case chat
    case feed
    case ideas
    case goals
    case activity
    case schedules

    var id: String { rawValue }

    var title: String {
        switch self {
        // Not "Chat": that key's Turkish names the main chat, and this row
        // opens whichever chat is open.
        case .chat: return String(localized: "sidebar.chat", defaultValue: "Chat")
        case .activity: return String(localized: "Activity")
        case .feed: return String(localized: "Feed")
        case .ideas: return String(localized: "Ideas")
        case .goals: return String(localized: "Goals")
        case .schedules: return String(localized: "Schedules")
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
        }
    }

    /// ⌘1 to ⌘6, in rail order.
    var shortcut: KeyEquivalent {
        switch self {
        case .chat: return "1"
        case .feed: return "2"
        case .ideas: return "3"
        case .goals: return "4"
        case .activity: return "5"
        case .schedules: return "6"
        }
    }
}

/// The diagnostics hook of the Mac root: a `screen` event on every
/// rail destination change.
struct MacScreenDiagnostics: ViewModifier {
    let selection: Destination?

    func body(content: Content) -> some View {
        content.onChange(of: selection) { _, destination in
            guard let destination else { return }
            Task {
                await DiagnosticsLog.shared.record(
                    .screen(at: .now, screen: destination.rawValue)
                )
            }
        }
    }
}
