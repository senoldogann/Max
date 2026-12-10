import MaxKit
import SwiftUI

@main
struct MaxMacApp: App {
    /// Shared so "Show live view" in the menu bar opens the main window's inspector.
    @State private var showInspector = false
    @State private var inspectorPanel: InspectorPanel = .live
    @State private var menuSession = MenuBarSession()

    var body: some Scene {
        WindowGroup(id: "main") {
            MacRootView(showInspector: $showInspector, inspectorPanel: $inspectorPanel)
        }
        .defaultSize(width: 1100, height: 720)

        Settings {
            MacPermissionsView()
        }

        MenuBarExtra {
            MaxMenuBar(
                session: menuSession,
                showInspector: $showInspector,
                inspectorPanel: $inspectorPanel
            )
        } label: {
            menuSession.status.icon.image
                .accessibilityLabel(menuSession.status.title)
        }
        .menuBarExtraStyle(.window)
    }
}
