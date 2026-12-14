import AppKit
import Combine
import MaxKit
import SwiftUI

@main
struct MaxMacApp: App {
    @NSApplicationDelegateAdaptor(MacLaunchDelegate.self) private var launchDelegate
    @Environment(\.openWindow) private var openWindow
    @Environment(\.scenePhase) private var scenePhase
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
    /// The problem-report outbox and window, shared by the Help menu,
    /// the menu bar, Settings and the root (which keeps its connection
    /// context current and flushes the outbox when Max is usable).
    @State private var reportCenter = MacReportCenter()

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
            // The window's minimum height comes from here, not from the
            // screen on show: a wrapped notice or state message would
            // otherwise grow the open window past the bottom of the screen.
            // 480 pt is the floor the welcome window keeps too.
            MaxWindowContent(minHeight: 480) {
                MacRootView(
                    approvalNotifier: approvalNotifier,
                    engineConnectionGeneration: engineInstall.connectionGeneration,
                    reportCenter: reportCenter,
                    showInspector: $showInspector,
                    inspectorPanel: $inspectorPanel
                )
            }
                .modifier(OnboardingLauncher(session: onboardingSession))
                // No window-wide tint: the chat reads the theme accent itself,
                // and the light ink accent of dark mode would turn the system's
                // white-on-tint controls unreadable.
                .appearanceSettings(appearance)
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
        .defaultSize(width: 1100, height: 720)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .commands {
            CommandGroup(after: .help) {
                ReportProblemMenuItem(center: reportCenter)
            }
        }

        // The welcome window, Settings and the menu bar keep the system
        // accent: the chat theme's accent is for the chat, and with the ink
        // theme in dark mode it would put white labels on near-white.
        Window("Welcome to Max", id: "onboarding") {
            MacOnboardingView(session: onboardingSession, agent: agentRegistration, engineInstall: engineInstall)
                .appearanceSettings(appearance)
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
        .defaultSize(width: 600, height: 620)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .windowResizability(.contentMinSize)

        // Its own window, not a sheet: a sheet inside the menu bar panel
        // loses clicks, so every entry point opens this one.
        Window("Report a Problem", id: MacReportCenter.windowID) {
            MacReportWindowView(center: reportCenter)
                .appearanceSettings(appearance)
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
        .defaultSize(width: 520, height: 600)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .windowResizability(.contentMinSize)

        Settings {
            MacSettingsView(
                onboarding: onboardingSession, agent: agentRegistration, engineInstall: engineInstall,
                reportCenter: reportCenter
            )
            .appearanceSettings(appearance)
            .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
        .defaultSize(width: 860, height: 640)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)

        MenuBarExtra {
            MaxMenuBar(
                session: menuSession,
                agent: agentRegistration,
                engineInstall: engineInstall,
                reportCenter: reportCenter,
                showInspector: $showInspector,
                inspectorPanel: $inspectorPanel
            )
            .appearanceSettings(appearance)
            .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        } label: {
            Image(nsImage: menuSession.status.icon.templateImage(size: 16))
                .accessibilityLabel(menuSession.status.title)
        }
        .menuBarExtraStyle(.window)
        .onChange(of: launchDelegate.didFinishLaunching, initial: true) { _, launched in
            if launched { refreshEngine() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { refreshEngine() }
        }
        .onChange(of: launchDelegate.hasMainWindowRequest, initial: true) { _, requested in
            guard requested else { return }
            Task { @MainActor in
                guard launchDelegate.takeMainWindowRequest() else { return }
                openWindow.openMaxMainWindow()
            }
        }
    }

    private func refreshEngine() {
        agentRegistration.refresh()
        engineInstall.startIfNeeded(agent: agentRegistration)
    }
}

/// Help → Report a Problem… lives with the report window environment.
private struct ReportProblemMenuItem: View {
    let center: MacReportCenter
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button("Report a Problem…") {
            openWindow.openReport(center: center)
        }
        // macOS never exposes this: a menu bar item reports its action
        // selector (`menuAction:`) as its identifier. Tests find it by place.
        .accessibilityIdentifier("help-report-problem")
    }
}
