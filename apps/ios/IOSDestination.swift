import MaxKit
import SwiftUI

/// The five icon-only tabs from `docs/design.md`, with the drawer, the profile and settings.
enum Destination: String, CaseIterable, Identifiable {
    case chat
    case feed
    case ideas
    case goals
    case library

    var id: String { rawValue }

    var title: String {
        switch self {
        case .chat: return String(localized: "Chat")
        case .feed: return String(localized: "Feed")
        case .ideas: return String(localized: "Ideas")
        case .goals: return String(localized: "Goals")
        case .library: return String(localized: "Library")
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

    /// The drawer's row for this destination.
    var drawerTab: DrawerTab {
        DrawerTab(id: rawValue, title: title, icon: icon)
    }
}

/// The diagnostics hooks of the iOS root: a `screen` event on every tab
/// change, and the snapshot write when the scene goes to the background,
/// so the trail survives the system killing the app there.
struct IOSDiagnosticsHooks: ViewModifier {
    let selection: Destination
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .onChange(of: selection) { _, destination in
                Task {
                    await DiagnosticsLog.shared.record(
                        .screen(at: .now, screen: destination.rawValue)
                    )
                }
            }
            .onChange(of: scenePhase) { _, phase in
                if phase == .background {
                    Task { await DiagnosticsLog.shared.writeSnapshot() }
                }
            }
    }
}
