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
    /// The segment itself is remembered per window; the menu bar bumps
    /// the request count and the window answers on its Live segment.
    @State private var showInspector = false
    /// Whether the settings card floats over the main window; owned here
    /// so the app menu's `⌘,` opens it even with no window up.
    @State private var showSettings = false
    @State private var liveViewRequestCount = 0
    /// Owned by the app and started with it, so the menu bar glyph, the Dock
    /// badge and the news about work that ends follow maxd whichever window is
    /// open, and with none open at all.
    @State private var statusPoller: MaxStatusPoller
    /// Owned by the app and fed by the status poller, so approval polling runs
    /// while Max runs, whichever window is open; the root view hears its clicks.
    @State private var approvalNotifier: ApprovalNotifier
    /// Owned by the app and fed by the status poller; the root view
    /// keeps its visible chat current (task 229).
    @State private var runNotifier: RunNotifier
    /// Shared so Settings can reopen the welcome window with the same state.
    @State private var onboardingSession = OnboardingSession()
    /// Owned by the app and started with it, so a device asking to pair is
    /// confirmed wherever the owner is, even with no window open.
    @State private var pairingNotifier: PairingNotifier
    /// The background agent's registration; onboarding and the menu bar read it.
    @State private var engineInstall = EngineInstallSession()
    @State private var agentRegistration = AgentRegistration(defaults: .standard)
    /// Max.app's own login item: registered on the first launch (on by
    /// default), so the menu bar item and the approval and pairing notices
    /// come back after a restart. Setup and Settings show its switch.
    @State private var loginItem: LoginItemRegistration
    /// The device's appearance settings, injected into every scene so
    /// the main window, Settings and the menu bar recolor together.
    @State private var appearance: AppearanceSettingsStore
    /// The problem-report outbox and window, shared by the Help menu,
    /// the menu bar, Settings and the root (which keeps its connection
    /// context current and flushes the outbox when Max is usable).
    @State private var reportCenter = MacReportCenter()
    /// Settings raises it after an owner erase; the main window drops its chat.
    @State private var ownerErase = OwnerEraseSignal()
    /// What the separate live viewer window shows, handed over by the
    /// inspector's "Expand".
    @State private var liveViewerState = LiveViewerWindowState()
    /// The quick-ask shortcut, its panel and the question it keeps. Owned by
    /// the app so the shortcut works with no window open.
    @State private var quickAsk: QuickAskController
    /// The app's one share drain (task 444), owned here so a second
    /// main window never drains the same inbox at the same time;
    /// the root binds it to its usable client.
    @State private var shareDrain = ShareDrainCoordinator()

    init() {
        // The windows take the saved choice before the first one shows, so a
        // pinned dark window never opens light first.
        let appearance = AppearanceSettingsStore()
        _appearance = State(initialValue: appearance)
        MacAppearance.apply(appearance.settings.mode)
        let approvalNotifier = ApprovalNotifier()
        let runNotifier = RunNotifier()
        let statusPoller = MaxStatusPoller(
            approvals: approvalNotifier, finishedRuns: runNotifier
        )
        statusPoller.start()
        _statusPoller = State(initialValue: statusPoller)
        _approvalNotifier = State(initialValue: approvalNotifier)
        _runNotifier = State(initialValue: runNotifier)
        let pairingNotifier = PairingNotifier()
        pairingNotifier.start()
        _pairingNotifier = State(initialValue: pairingNotifier)
        let quickAsk = QuickAskController(
            store: QuickAskShortcutStore(), pending: PendingQuickAskStore()
        )
        quickAsk.start()
        _quickAsk = State(initialValue: quickAsk)
        let loginItem = LoginItemRegistration(defaults: .standard)
        loginItem.registerOnLaunch()
        _loginItem = State(initialValue: loginItem)
    }

    var body: some Scene {
        Window("Max", id: "main") {
            // The window's minimum height comes from here, not from the
            // screen on show: a wrapped notice or state message would
            // otherwise grow the open window past the bottom of the screen.
            // 480 pt is the floor the welcome window keeps too.
            MaxWindowContent(minHeight: 480) {
                MacRootView(
                    approvalNotifier: approvalNotifier,
                    statusPoller: statusPoller,
                    runNotifier: runNotifier,
                    quickAsk: quickAsk.pending,
                    engineConnectionGeneration: engineInstall.connectionGeneration,
                    reportCenter: reportCenter,
                    ownerErase: ownerErase,
                    showInspector: $showInspector,
                    showSettings: $showSettings,
                    settingsDependencies: MacSettingsDependencies(
                        onboarding: onboardingSession, agent: agentRegistration,
                        loginItem: loginItem, engineInstall: engineInstall,
                        reportCenter: reportCenter, quickAsk: quickAsk,
                        ownerErase: ownerErase, shareDrain: shareDrain
                    ),
                    liveViewRequestCount: liveViewRequestCount,
                    liveViewerState: liveViewerState,
                    shareDrain: shareDrain
                )
            }
                .modifier(
                    OnboardingLauncher(session: onboardingSession, engineInstall: engineInstall)
                )
                // No window-wide tint: the chat reads the theme accent itself,
                // and the light ink accent of dark mode would turn the system's
                // white-on-tint controls unreadable.
                .appearanceSettings(appearance)
                .macAppearance(appearance.settings.mode)
                .onReceive(
                    NotificationCenter.default.publisher(
                        for: NSApplication.willTerminateNotification
                    )
                ) { _ in
                    quickAsk.stop()
                    DiagnosticsLog.shared.writeSnapshotAndWait(timeout: .seconds(2))
                }
        }
        .defaultSize(width: 1100, height: 720)
        // No title bar chrome: the traffic lights sit in the rail's top
        // area over the background (`docs/mac-design.md`).
        .windowStyle(.hiddenTitleBar)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .commands {
            MacNewChatCommands()
            // Settings is a card over the main window, not a `Settings`
            // scene, so the app menu item and its `⌘,` are spelled out,
            // after About where the system puts it.
            CommandGroup(after: .appInfo) {
                Button {
                    showSettings.toggle()
                    if showSettings {
                        openWindow(id: "main")
                        NSApp.activate()
                    }
                } label: {
                    Text("Settings")
                }
                .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(after: .help) {
                ReportProblemMenuItem(center: reportCenter)
            }
        }

        // The welcome window and the menu bar keep the system
        // accent: the chat theme's accent is for the chat, and with the ink
        // theme in dark mode it would put white labels on near-white.
        Window("Welcome to Max", id: "onboarding") {
            MacOnboardingView(
                session: onboardingSession, agent: agentRegistration, loginItem: loginItem,
                engineInstall: engineInstall
            )
                .appearanceSettings(appearance)
                .macAppearance(appearance.settings.mode)
        }
        .defaultSize(width: 720, height: 720)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .windowResizability(.contentMinSize)

        // Its own window, not a sheet: a sheet inside the menu bar panel
        // loses clicks, so every entry point opens this one.
        Window("Report a Problem", id: MacReportCenter.windowID) {
            MacReportWindowView(center: reportCenter)
                .appearanceSettings(appearance)
                .macAppearance(appearance.settings.mode)
        }
        .defaultSize(width: 520, height: 600)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .windowResizability(.contentMinSize)

        // The live picture in its own window, opened from the inspector's
        // "Expand" or a double click on its picture. It shares the
        // inspector's streams, so closing it stops nothing behind it.
        Window("Live view", id: LiveViewerWindowState.windowID) {
            LiveViewerWindowView(state: liveViewerState)
                .appearanceSettings(appearance)
                .macAppearance(appearance.settings.mode)
        }
        .defaultSize(width: 960, height: 640)
        // No system title duplicating the viewer's own "Live view" title;
        // the traffic lights float over the background as in the main
        // window (`docs/mac-design.md`).
        .windowStyle(.hiddenTitleBar)
        .defaultLaunchBehavior(.suppressed)
        .restorationBehavior(.disabled)
        .windowResizability(.contentMinSize)

        MenuBarExtra {
            MaxMenuBar(
                session: statusPoller,
                agent: agentRegistration,
                engineInstall: engineInstall,
                reportCenter: reportCenter,
                onOpenApprovals: {
                    approvalNotifier.openApprovals(approvalID: nil)
                    openWindow.openMaxMainWindow()
                },
                showInspector: $showInspector,
                liveViewRequestCount: $liveViewRequestCount
            )
            .appearanceSettings(appearance)
            .macAppearance(appearance.settings.mode)
        } label: {
            Image(nsImage: statusPoller.status.icon.templateImage(size: 16))
                .accessibilityLabel(statusPoller.status.title)
                .accessibilityIdentifier("menu-bar-extra")
                // The label lives as long as the app, so a question sent
                // from the panel opens the window even when none is open.
                .modifier(QuickAskWindowOpener(pending: quickAsk.pending))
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
        loginItem.refresh()
        engineInstall.startIfNeeded(agent: agentRegistration)
    }
}

/// Replaces File → New Window rather than racing the rail for Command-N.
/// Only the ready main scene supplies an action, even if another window is key.
private struct MacNewChatCommands: Commands {
    @FocusedValue(\.maxNewChat) private var newChat

    var body: some Commands {
        CommandGroup(replacing: .newItem) {
            Button("New chat") { newChat?.perform() }
                .keyboardShortcut("n", modifiers: .command)
                .disabled(newChat?.isEnabled != true)
        }
    }
}

struct MacNewChatCommand {
    let isEnabled: Bool
    let perform: @MainActor () -> Void
}

extension FocusedValues {
    @Entry var maxNewChat: MacNewChatCommand?
}

/// Brings the main window forward when the quick-ask panel sends a question:
/// the question is sent in that window's chat and the reply shows there. A
/// view of its own, because `openWindow` lives in a view's environment.
private struct QuickAskWindowOpener: ViewModifier {
    let pending: PendingQuickAskStore
    @Environment(\.openWindow) private var openWindow

    func body(content: Content) -> some View {
        content.onChange(of: pending.revision) { _, _ in
            openWindow(id: "main")
            NSApp.activate()
        }
    }
}

/// Help → Report a Problem… lives with the report window environment.
private struct ReportProblemMenuItem: View {
    let center: MacReportCenter
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button {
            openWindow.openReport(center: center)
        } label: {
            Label {
                Text("Report a Problem…")
            } icon: {
                Image(nsImage: MaxIcon.reportProblem.templateImage(size: 16))
            }
        }
        // macOS never exposes this: a menu bar item reports its action
        // selector (`menuAction:`) as its identifier. Tests find it by place.
        .accessibilityIdentifier("help-report-problem")
    }
}

/// Applies the Appearance choice to every Mac window.
///
/// `preferredColorScheme` is a one-way pin on the Mac: nil does not take a
/// scheme off a window again, so after a switch from Light to System the
/// windows stayed light while macOS was dark. The application's appearance
/// takes nil, which is the system, and every window and panel follows it,
/// the settings card inside the main window included.
@MainActor
private struct MacAppearance: ViewModifier {
    let mode: AppearanceChoice

    func body(content: Content) -> some View {
        content
            .onAppear { Self.apply(mode) }
            .onChange(of: mode) { _, updated in Self.apply(updated) }
    }

    /// Pins every window to the choice, and hands them back to the system on
    /// System.
    static func apply(_ mode: AppearanceChoice) {
        // `NSApplication.shared`, not `NSApp`: this also runs from the App's
        // init, before AppKit has set the `NSApp` global.
        guard let name = appearanceName(for: mode) else {
            NSApplication.shared.appearance = nil
            return
        }
        NSApplication.shared.appearance = NSAppearance(named: NSAppearance.Name(rawValue: name))
    }
}

extension View {
    /// Applies the Appearance choice on this Mac. See `MacAppearance`.
    fileprivate func macAppearance(_ mode: AppearanceChoice) -> some View {
        modifier(MacAppearance(mode: mode))
    }
}
