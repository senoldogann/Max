import AppKit
import MaxKit
import SwiftUI

/// The Mac settings card's content (`MacSettingsCard`): a section list
/// on the left, the selected section's grouped cards on the right. The
/// first sections are the iOS Settings list exactly — same items, same
/// order, same names, from `SettingsCatalog` — and the Mac-only built
/// sections, Engine, Quick ask, Claude, Browser, Reports and Setup, follow after
/// a divider. Nothing unbuilt is listed, and the list's foot pins the
/// app version instead of a log out Max does not have; Check for
/// updates joins it when the updater has a screen.
///
/// Devices and Permissions share one client to Max on this Mac, read
/// again whenever the card opens or the app comes forward, so a
/// restarted engine with a new token never leaves the panes stuck.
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
    /// The section last shown in this window, so reopening the card
    /// lands where the owner left it, as the Settings window did.
    /// Internal, with `engineFeatures` and `supportsSkills`, because
    /// the section list lives in `MacSettingsCard.swift`.
    @SceneStorage("macSettingsPane") private var storedSelection =
        MacSettingsPane.devices.rawValue
    var selection: MacSettingsPane {
        get { MacSettingsPane(rawValue: storedSelection) ?? .devices }
        nonmutating set { storedSelection = newValue.rawValue }
    }
    @State private var connection: SettingsConnection = .connecting
    /// The engine's optional features, read once per connection: a sidebar row
    /// behind one is listed only when the engine has it. Nil before the answer
    /// and while Max is not reachable, which keeps such a row out.
    @State var engineFeatures: Set<EngineFeature>?
    @State private var skillsLookup: UInt64 = 0
    @State private var skillsToken: String?

    var supportsSkills: Bool {
        guard case .connected(let token, _) = connection else { return false }
        return skillsToken == token
    }

    var body: some View {
        HStack(spacing: 0) {
            sectionList
                .frame(width: 240)
            Rectangle()
                .fill(MaxTheme.ColorToken.separator.color)
                .frame(width: 1)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                MaxTheme.verbatim(selection.title, style: .screenTitle)
                    .padding(.leading, 24)
                    .padding(.top, 20)
                    .accessibilityIdentifier("settings-title")
                detail
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    // The panes' grouped forms draw their cards on the
                    // card's own surface, not on a window background.
                    .scrollContentBackground(.hidden)
            }
        }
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
        case .approvals:
            connected { client, token in
                ApprovalHistoryScreen(client: client)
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
        case .notifications:
            connected { client, token in
                MacPushPreferencesPane(client: client)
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
        case .browser:
            connected { client, token in
                MacBrowserSettingsPane(client: client)
                    .id(token)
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
                .maxPointerCursor()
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
                    .maxPointerCursor()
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
