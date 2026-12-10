import MaxKit
import SwiftUI

@main
struct MaxMacApp: App {
    /// Shared so "Show live view" in the menu bar opens the main window's inspector.
    @State private var showInspector = false
    @State private var inspectorPanel: InspectorPanel = .live
    @State private var menuSession = MenuBarSession()
    /// Shared so Settings can reopen the welcome window with the same state.
    @State private var onboardingSession = OnboardingSession()

    var body: some Scene {
        WindowGroup(id: "main") {
            MacRootView(showInspector: $showInspector, inspectorPanel: $inspectorPanel)
                .modifier(OnboardingLauncher(session: onboardingSession))
        }
        .defaultSize(width: 1100, height: 720)

        Window("Welcome to Max", id: "onboarding") {
            MacOnboardingView(session: onboardingSession)
        }
        .defaultSize(width: 560, height: 480)
        .windowResizability(.contentMinSize)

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
