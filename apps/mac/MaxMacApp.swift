import AppKit
import Combine
import MaxKit
import SwiftUI

@main
struct MaxMacApp: App {
    /// Shared so "Show live view" in the menu bar opens the main window's inspector.
    @State private var showInspector = false
    @State private var inspectorPanel: InspectorPanel = .live
    @State private var menuSession = MenuBarSession()
    /// Owned by the app and started with it, so approval polling runs while
    /// Max runs, whichever window is open; the root view hears its clicks.
    @State private var approvalNotifier: ApprovalNotifier
    /// Shared so Settings can reopen the welcome window with the same state.
    @State private var onboardingSession = OnboardingSession()
    /// Owned by the app and started with it, so a device asking to pair is
    /// confirmed wherever the owner is, even with no window open.
    @State private var pairingNotifier: PairingNotifier
    /// The background agent's registration; onboarding and the menu bar read it.
    @State private var engineInstall = EngineInstallSession()
    @State private var agentRegistration = AgentRegistration(defaults: .standard)
    /// The device's appearance settings, injected into every scene so
    /// the main window, Settings and the menu bar recolor together.
    @State private var appearance = AppearanceSettingsStore()

    init() {
        let approvalNotifier = ApprovalNotifier()
        approvalNotifier.start()
        _approvalNotifier = State(initialValue: approvalNotifier)
        let pairingNotifier = PairingNotifier()
        pairingNotifier.start()
        _pairingNotifier = State(initialValue: pairingNotifier)
    }

    var body: some Scene {
        WindowGroup(id: "main") {
            MacRootView(
                approvalNotifier: approvalNotifier,
                engineConnectionGeneration: engineInstall.connectionGeneration,
                showInspector: $showInspector,
                inspectorPanel: $inspectorPanel
            )
                .modifier(OnboardingLauncher(session: onboardingSession))
                .task { engineInstall.startIfNeeded(agent: agentRegistration) }
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
                    agentRegistration.refresh()
                    engineInstall.startIfNeeded(agent: agentRegistration)
                }
                // No window-wide tint: the chat reads the theme accent itself,
                // and the light ink accent of dark mode would turn the system's
                // white-on-tint controls unreadable.
                .appearanceSettings(appearance)
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
                .onReceive(
                    NotificationCenter.default.publisher(
                        for: NSApplication.willTerminateNotification
                    )
                ) { _ in
                    DiagnosticsLog.shared.writeSnapshotAndWait(timeout: .seconds(2))
                }
        }
        .defaultSize(width: 1100, height: 720)

        Window("Welcome to Max", id: "onboarding") {
            MacOnboardingView(session: onboardingSession, agent: agentRegistration, engineInstall: engineInstall)
                .appearanceSettings(appearance)
                .tint(Color(pair: appearance.tokens.accent))
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
        .defaultSize(width: 560, height: 480)
        .windowResizability(.contentMinSize)

        Settings {
            MacSettingsView()
                .appearanceSettings(appearance)
                .tint(Color(pair: appearance.tokens.accent))
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }

        MenuBarExtra {
            MaxMenuBar(
                session: menuSession,
                agent: agentRegistration,
                engineInstall: engineInstall,
                showInspector: $showInspector,
                inspectorPanel: $inspectorPanel
            )
            .appearanceSettings(appearance)
            .tint(Color(pair: appearance.tokens.accent))
            .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        } label: {
            menuSession.status.icon.image
                .accessibilityLabel(menuSession.status.title)
        }
        .menuBarExtraStyle(.window)
    }
}
