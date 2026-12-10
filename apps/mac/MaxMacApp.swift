import MaxKit
import SwiftUI

@main
struct MaxMacApp: App {
    /// Shared so "Show live view" in the menu bar opens the main window's inspector.
    @State private var showInspector = false
    @State private var inspectorPanel: InspectorPanel = .live
    @State private var menuSession = MenuBarSession()
    /// Owned by the app so approval polling runs while Max runs, whichever
    /// window is open; the root view hears its notification clicks.
    @State private var approvalNotifier = ApprovalNotifier()
    /// Shared so Settings can reopen the welcome window with the same state.
    @State private var onboardingSession = OnboardingSession()
    /// Owned by the app so a device asking to pair is confirmed wherever
    /// the owner is, not only while Settings is open.
    @State private var pairingNotifier = PairingNotifier()
    @AppStorage("appearance") private var appearance: AppearanceChoice = .system

    var body: some Scene {
        WindowGroup(id: "main") {
            MacRootView(
                approvalNotifier: approvalNotifier,
                showInspector: $showInspector,
                inspectorPanel: $inspectorPanel
            )
                .modifier(OnboardingLauncher(session: onboardingSession))
                .task { pairingNotifier.start() }
                .preferredColorScheme(colorScheme(for: appearance))
        }
        .defaultSize(width: 1100, height: 720)

        Window("Welcome to Max", id: "onboarding") {
            MacOnboardingView(session: onboardingSession)
        }
        .defaultSize(width: 560, height: 480)
        .windowResizability(.contentMinSize)

        Settings {
            MacPermissionsView()
                .preferredColorScheme(colorScheme(for: appearance))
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
