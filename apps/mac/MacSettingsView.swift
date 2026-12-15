import AppKit
import MaxKit
import SwiftUI

/// The Mac Settings window: a sidebar of sections, opening on the first
/// one. The first sections are the iOS Settings list exactly — same
/// items, same order, same names, from `SettingsCatalog` — and the
/// Mac-only built sections, Engine, Quick ask, Claude, Reports and Setup, follow after a separator.
/// Nothing unbuilt is listed.
///
/// Every pane is a grouped form; the pane's name is the window's title.
/// Devices and Permissions share one client to Max on this Mac, read
/// again whenever the window or the app comes forward, so a restarted
/// engine with a new token never leaves the panes stuck.
struct MacSettingsView: View {
    let onboarding: OnboardingSession
    let agent: AgentRegistration
    let loginItem: LoginItemRegistration
    let engineInstall: EngineInstallSession
    /// The shared problem-report center, for the Reports pane's counts
    /// and its button into the report window.
    let reportCenter: MacReportCenter
    /// The app's quick-ask shortcut, which the Quick ask pane changes.
    let quickAsk: QuickAskController
    /// Raised after an owner erase, so the main window drops its live chat.
    let ownerErase: OwnerEraseSignal
    /// The app's one share drain; the erase clears its inbox here,
    /// even with no main window open (task 673).
    let shareDrain: ShareDrainCoordinator

    @Environment(\.openWindow) private var openWindow
    @AppStorage(dictationLocaleDefaultsKey) private var dictationLocale =
        defaultDictationLocaleIdentifier(appLanguage: appInterfaceLocale(bundle: .main))
    @State private var selection: MacSettingsPane = .devices
    @State private var connection: SettingsConnection = .connecting
    /// The engine's optional features, read once per connection: a sidebar row
    /// behind one is listed only when the engine has it. Nil before the answer
    /// and while Max is not reachable, which keeps such a row out.
    @State private var engineFeatures: Set<EngineFeature>?
    @State private var skillsLookup: UInt64 = 0
    @State private var skillsToken: String?

    private var supportsSkills: Bool {
        guard case .connected(let token, _) = connection else { return false }
        return skillsToken == token
    }

    var body: some View {
        NavigationSplitView {
            List(selection: $selection) {
                Section {
                    ForEach(
                        MacSettingsPane.mirrored(engineFeatures: engineFeatures, supportsSkills: supportsSkills)
                    ) { pane in
                        sidebarRow(pane)
                    }
                }
                Section {
                    ForEach(MacSettingsPane.macOnly) { pane in
                        sidebarRow(pane)
                    }
                }
            }
            .navigationSplitViewColumnWidth(min: 180, ideal: 200)
            .toolbar(removing: .sidebarToggle)
        } detail: {
            detail
                .frame(minWidth: 500, idealWidth: 640)
                .navigationTitle(selection.title)
        }
        .frame(minWidth: 720, idealWidth: 860, minHeight: 540, idealHeight: 640)
        .onAppear(perform: refreshSettingsConnection)
        .task(id: skillsLookup) { await discoverSkills() }
        .task(id: connection.token) { await loadEngineFeatures() }
        .onReceive(
            NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
        ) { _ in
            refreshSettingsConnection()
        }
        .onReceive(
            NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)
        ) { _ in
            refreshSettingsConnection()
        }
    }

    /// Reads the engine's features, so a sidebar row appears only where the
    /// engine has its route. Without a live client there is nothing to ask.
    private func loadEngineFeatures() async {
        guard case .connected(_, let client) = connection else {
            engineFeatures = nil
            return
        }
        engineFeatures = await readEngineFeatures(client)
    }

    private func refreshSettingsConnection() {
        connection = readSettingsConnection(keeping: connection)
        skillsLookup &+= 1
    }

    private func discoverSkills() async {
        let lookup = skillsLookup
        guard case .connected(let token, let client) = connection else {
            skillsToken = nil
            if selection == .skills { selection = .devices }
            return
        }
        let info = try? await client.serverInfo()
        guard !Task.isCancelled, lookup == skillsLookup else { return }
        let enabled = info.map {
            compatibility(server: $0, client: .current) == .ok && $0.supportsSkills
        } == true
        skillsToken = enabled ? token : nil
        if !enabled && selection == .skills { selection = .devices }
    }

    private func sidebarRow(_ pane: MacSettingsPane) -> some View {
        Label {
            Text(verbatim: pane.title)
        } icon: {
            pane.icon.view(size: 16)
        }
        .accessibilityIdentifier("settings-section-\(pane.rawValue)")
        .tag(pane)
    }

    @ViewBuilder
    private var detail: some View {
        switch selection {
        case .devices:
            connected { client, token in
                Form {
                    MacDevicesSection(client: client, showEngineSettings: { selection = .engine })
                        .id(token)
                }
                .formStyle(.grouped)
            }
        case .permissions:
            connected { client, token in
                PermissionPolicyScreen(client: client, surface: .mac)
                    .id(token)
            }
        case .appearance:
            AppearanceSettingsScreen()
        case .privacy:
            connected { client, token in
                PrivacyScreen(
                    client: client, surface: .mac,
                    onErased: {
                        // The files go now, even with no window open; the
                        // window's live chat goes through the signal.
                        // The share inbox clears too, started before
                        // the signal so the window waits for this
                        // clear instead of racing it.
                        ChatCacheStore.afterOwnerErase(.inCachesDirectory())()
                        Task { await shareDrain.clearInbox() }
                        ownerErase.erased()
                    }
                )
                    .id(token)
            }
        case .engine:
            connected { client, token in
                MacEngineSettingsPane(client: client)
                    .id(token)
            }
        case .claude:
            connected { client, token in
                MacClaudeSettingsPane(client: client)
                    .id(token)
            }
        case .about:
            AboutScreen(
                appVersion: readAppVersion(in: .main),
                surface: .mac,
                client: connection.client
            )
            // A reconnect builds the screen on the new client and loads again.
            .id(connection.token)
        case .dictation:
            dictationPane
        case .skills:
            if supportsSkills {
                connected { client, token in
                    SkillsSettingsView(client: client)
                        .id(token)
                }
            }
        case .reports:
            MacReportsPane(center: reportCenter)
        case .quickAsk:
            QuickAskSettingsPane(controller: quickAsk)
        case .setup:
            setupPane
        }
    }

    /// A pane that needs Max on this Mac: its content once there is a
    /// client, a spinner on the first frame, and the shared failure state
    /// while Max has not written its token yet.
    @ViewBuilder
    private func connected<Content: View>(
        @ViewBuilder content: (MaxClient, String) -> Content
    ) -> some View {
        switch connection {
        case .connecting:
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        case .connected(let token, let client):
            content(client, token)
        case .failed(let message):
            ScrollView {
                MaxStateView(
                    icon: .alert, title: "Max isn’t running", failure: message,
                    action: MaxStateAction(
                        title: "Try again", isRunning: false,
                        perform: refreshSettingsConnection
                    )
                )
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            }
        }
    }

    // MARK: - Dictation

    private var dictationPane: some View {
        Form {
            Section {
                Picker("Language", selection: $dictationLocale) {
                    Text(verbatim: dictationLanguageName(stored: "tr-TR")).tag("tr-TR")
                    Text(verbatim: dictationLanguageName(stored: "en-US")).tag("en-US")
                }
                .pickerStyle(.segmented)
                LabeledContent {
                    HStack(spacing: 8) {
                        Text(verbatim: dictationModelStatusText(onboarding.modelState))
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        DictationInstallButton(session: onboarding)
                    }
                } label: {
                    Text("Dictation model")
                }
                if onboarding.modelState == .downloading {
                    ProgressView()
                        .progressViewStyle(.linear)
                        .accessibilityLabel("Downloading the dictation model")
                }
            } footer: {
                MaxTheme.text("Max turns your speech into text on this device.", style: .caption)
            }
        }
        .formStyle(.grouped)
        .task(id: dictationLocale) { await onboarding.refreshModelState() }
    }

    // MARK: - Setup

    private var setupPane: some View {
        Form {
            SetupChecklist(
                session: onboarding, agent: agent, loginItem: loginItem, engineInstall: engineInstall
            )
            Section {
                HStack {
                    Spacer()
                    Button("Show welcome window") {
                        openWindow(id: "onboarding")
                    }
                }
            }
        }
        .formStyle(.grouped)
        .task(id: setupCanReadGrants(engineInstall.stage)) {
            guard setupCanReadGrants(engineInstall.stage) else { return }
            await onboarding.refresh()
        }
    }
}

/// One sidebar section. Devices, Permissions, Appearance, Dictation, About and
/// Privacy mirror the iOS catalog, in its order; Engine, Quick ask, Claude, Reports
/// and Setup exist only on the Mac.
enum MacSettingsPane: String, CaseIterable, Identifiable {
    case devices
    case permissions
    case appearance
    case privacy
    case claude
    case about
    case dictation
    case skills
    case engine
    case quickAsk
    case reports
    case setup

    var id: String { rawValue }

    /// The sections that mirror the iOS Settings list: one per catalog row,
    /// in the catalog's order, so the two apps' lists never drift apart.
    static func mirrored(engineFeatures: Set<EngineFeature>?, supportsSkills: Bool) -> [MacSettingsPane] {
        SettingsCatalog.groups(for: engineFeatures, supportsSkills: supportsSkills).flatMap { $0 }
            .compactMap { MacSettingsPane(rawValue: $0.id.lowercased()) }
    }

    /// The sections whose screens only the Mac has, after the mirrored ones.
    static var macOnly: [MacSettingsPane] { [.engine, .quickAsk, .claude, .reports, .setup] }

    /// The iOS Settings row this section mirrors, when it has one.
    var catalogItem: SettingsItem? {
        switch self {
        case .devices, .permissions, .appearance, .dictation, .about, .privacy:
            SettingsCatalog.rows.first { $0.id == rawValue.capitalized }
        case .skills:
            SettingsCatalog.skillsItem
        case .engine, .quickAsk, .claude, .reports, .setup:
            nil
        }
    }

    var title: String {
        if let catalogItem {
            return catalogItem.title
        }
        switch self {
        case .engine:
            return String(localized: "Engine")
        case .quickAsk:
            return String(localized: "Quick ask")
        case .claude:
            return String(localized: "Claude")
        case .reports:
            return String(localized: "Reports")
        case .setup:
            return String(localized: "Setup")
        case .devices, .permissions, .appearance, .dictation, .skills, .about, .privacy:
            return rawValue.capitalized
        }
    }

    var icon: MaxIcon {
        if let catalogItem {
            return catalogItem.icon
        }
        switch self {
        case .engine:
            return .plug
        case .quickAsk:
            return .chat
        case .claude:
            return .zap
        case .reports:
            return .reportProblem
        case .setup, .devices, .permissions, .appearance, .dictation, .skills, .about, .privacy:
            return .listChecks
        }
    }
}

/// The Settings window's way to Max on this Mac.
enum SettingsConnection {
    /// The first frame, before the token is read.
    case connecting
    /// A client with the token Max last wrote.
    case connected(token: String, client: MaxClient)
    /// No token yet: Max has not started.
    case failed(String)

    /// The token of the live connection, or nil before one is open.
    var token: String? {
        if case .connected(let token, _) = self {
            return token
        }
        return nil
    }

    /// The live client, or nil before Max has written its token.
    var client: MaxClient? {
        if case .connected(_, let client) = self {
            return client
        }
        return nil
    }
}

/// Reads Max's token again. The same token keeps the current client, so
/// the panes keep their state; a new one makes a new client, and the
/// panes reload with it.
@MainActor
func readSettingsConnection(keeping current: SettingsConnection) -> SettingsConnection {
    let engineURL = MacConnection.engineURL
    do {
        let token = try LocalDeviceToken.read(dataDirectory: LocalDeviceToken.defaultDataDirectory())
        if case .connected(let known, _) = current, known == token {
            return current
        }
        let client = MaxClient(
            baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared
        )
        return .connected(token: token, client: client)
    } catch {
        return .failed(localEngineErrorText(for: error))
    }
}
