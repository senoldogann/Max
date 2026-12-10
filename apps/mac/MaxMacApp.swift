import MaxKit
import SwiftUI

@main
struct MaxMacApp: App {
    /// Shared so "Show live view" in the menu bar opens the main window's inspector.
    @State private var showLive = false
    @State private var menuSession = MenuBarSession()

    var body: some Scene {
        WindowGroup(id: "main") {
            MacRootView(showLive: $showLive)
        }
        .defaultSize(width: 1100, height: 720)

        MenuBarExtra {
            MaxMenuBar(session: menuSession, showLive: $showLive)
        } label: {
            menuSession.status.icon.image
                .accessibilityLabel(menuSession.status.title)
        }
        .menuBarExtraStyle(.window)
    }
}
