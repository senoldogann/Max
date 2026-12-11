import AppKit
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
    @AppStorage("appearance") private var appearance: AppearanceChoice = .system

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
                showInspector: $showInspector,
                inspectorPanel: $inspectorPanel
            )
                .modifier(OnboardingLauncher(session: onboardingSession))
                .preferredColorScheme(colorScheme(for: appearance))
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
