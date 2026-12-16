import MaxKit
import SwiftUI

/// What Max needs on this Mac, as the sections of a grouped form: running
/// in the background, the macOS permissions, the power settings that keep
/// it reachable, and the dictation model. The welcome window and
/// Settings → Setup both show it, so the two always agree.
///
/// The grants are read only once the engine is ready: before that, maxd
/// has no token to answer with, and its absence is not a failure.
struct SetupChecklist: View {
    let session: OnboardingSession
    let agent: AgentRegistration
    let loginItem: LoginItemRegistration
    let engineInstall: EngineInstallSession
    @Environment(\.openURL) private var openURL
    @Environment(\.locale) private var locale
    @AppStorage(dictationLocaleDefaultsKey) private var dictationLocale =
        defaultDictationLocaleIdentifier(appLanguage: appInterfaceLocale(bundle: .main))
    /// This Mac's sleep setting, read when the page appears; nil until the
    /// read answers, so the row never claims a state it has not seen.
    @State private var sleepSetting: MacSleepSetting?

    var body: some View {
        Section {
            EngineInstallStatusView(session: engineInstall) { engineInstall.retry(agent: agent) }
                .accessibilityIdentifier("setup-install-row")
            agentRow
            loginItemRow
        } header: {
            Text("Background")
        }
        Section {
            grants
        } header: {
            Text("macOS permissions")
        }
        Section {
            if let sleepSetting {
                sleepRow(sleepSetting)
            }
        } header: {
            Text("Power")
        }
        .task {
            sleepSetting = await readMacSleepSetting()
        }
        Section {
            dictationRow
        } header: {
            Text("Dictation")
        }
    }

    // MARK: - Power

    /// The Mac's sleep setting: a Mac that sleeps cannot answer the iPhone,
    /// so the row says what the Mac does when idle on power and, while it
    /// sleeps, offers the pane that stops it.
    private func sleepRow(_ setting: MacSleepSetting) -> some View {
        let copy = macSleepRowCopy(setting: setting, locale: locale)
        return HStack(spacing: 10) {
            MaxIcon.moon.view(size: MaxTheme.Spacing.smallIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: copy.title)
                MaxTheme.verbatim(copy.detail, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 12)
            if copy.showsSettingsButton, let url = macPowerSettingsURL {
                Button("Open System Settings") {
                    openURL(url)
                }
                .maxPointerCursor()
                .controlSize(.small)
                .accessibilityLabel("Open System Settings for sleep")
            }
        }
        .accessibilityIdentifier("setup-sleep-row")
    }

    // MARK: - Background agent

    /// The agent's status as the row's title, what it means under it, and
    /// the one way forward: approve it in Login Items, or start it here.
    private var agentRow: some View {
        HStack(spacing: 10) {
            MaxIcon.circlePlay.view(size: MaxTheme.Spacing.smallIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .overlay(alignment: .bottomTrailing) {
                    Circle()
                        .fill(agent.status.dotToken.color)
                        .frame(width: 6, height: 6)
                        .offset(x: 2, y: 2)
                }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: agent.status.label)
                MaxTheme.verbatim(agent.status.detail, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                if let errorText = agent.errorText {
                    MaxTheme.verbatim(errorText, style: .caption, color: .textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 12)
            agentControl
        }
        .accessibilityIdentifier("setup-agent-row")
    }

    @ViewBuilder
    private var agentControl: some View {
        if agent.status.needsApproval {
            Button("Open System Settings") {
                agent.openLoginItemsSettings()
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityLabel("Open System Settings for Login Items")
        } else if agent.status.canRegister
            && (engineInstall.isReady || engineInstall.stage == .awaitingApproval)
        {
            Button("Start") {
                agent.register()
                engineInstall.startIfNeeded(agent: agent)
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityLabel("Start Max in the background")
        }
    }

    // MARK: - Opening at login

    /// "Open Max at login", on by default: the app itself comes back after a
    /// restart, so the menu bar item and the approval and pairing notices do
    /// too. The switch is what macOS reports, so a failed registration flips
    /// it back and the row says what to do.
    private var loginItemRow: some View {
        HStack(spacing: 10) {
            // The empty icon column keeps this row's text on the inset
            // of the icon rows around it (16 pt glyph + 10 pt gap).
            Color.clear
                .frame(width: MaxTheme.Spacing.smallIconSize, height: 1)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Toggle(isOn: loginItemSwitch) {
                    Text("Open Max at login")
                }
                .toggleStyle(.maxSwitch)
                .accessibilityIdentifier("login-item-switch")
                MaxTheme.verbatim(
                    "\(loginItem.status.label) · \(loginItem.status.detail)", style: .caption
                )
                .fixedSize(horizontal: false, vertical: true)
                if let errorText = loginItem.errorText {
                    MaxTheme.verbatim(errorText, style: .caption, color: .textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 12)
            if loginItem.status.needsApproval {
                Button("Open System Settings") {
                    loginItem.openLoginItemsSettings()
                }
                .maxPointerCursor()
                .controlSize(.small)
                .accessibilityLabel("Open System Settings for Login Items")
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("setup-login-item-row")
    }

    /// Turning the switch on registers Max at login; turning it off
    /// unregisters it, once macOS has dropped the item.
    private var loginItemSwitch: Binding<Bool> {
        Binding(
            get: { loginItem.isOn },
            set: { isOn in
                Task {
                    if isOn {
                        loginItem.enable()
                    } else {
                        await loginItem.disable()
                    }
                }
            }
        )
    }

    // MARK: - Grants

    @ViewBuilder
    private var grants: some View {
        if !setupCanReadGrants(engineInstall.stage) {
            if setupIsWaitingForEngine(engineInstall.stage) {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    MaxTheme.text("Getting Max ready…", style: .caption)
                }
            } else {
                MaxTheme.text("Max shows these once it is running.", style: .caption)
            }
        } else if let errorText = session.errorText {
            HStack(spacing: 10) {
                MaxIcon.alert.view(size: MaxTheme.Spacing.smallIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(errorText, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 12)
                Button("Try again") {
                    Task { await session.refresh() }
                }
                .maxPointerCursor()
                .controlSize(.small)
                .accessibilityLabel("Try to read the grants again")
            }
        } else if session.isLoading && session.steps.isEmpty {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                MaxTheme.text("Checking the grants…", style: .caption)
            }
        } else {
            ForEach(session.steps) { step in
                grantRow(step)
            }
            // The microphone is this app's own grant, read locally
            // beside MaxAgent's (task 870).
            MacMicrophonePermissionRow()
        }
    }

    private func grantRow(_ step: OnboardingStep) -> some View {
        HStack(spacing: 10) {
            setupGrantIcon(step.pane).view(size: MaxTheme.Spacing.smallIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                titleLine(step.title, requirement: step.requirement)
                MaxTheme.verbatim(step.detail, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 12)
            PermissionStatusLabel(presentation: step.statusPresentation)
            grantControl(step)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("permission-row-\(step.id)")
    }

    /// A missing grant's one way forward (tasks 440, 870): the click
    /// asks macOS first, then opens the pane when a switch still needs
    /// flipping there. Full Disk Access keeps the Finder reveal.
    @ViewBuilder
    private func grantControl(_ step: OnboardingStep) -> some View {
        if step.showsSettingsButton, let kind = PermissionRequestKind(pane: step.pane) {
            if session.askingRowID == step.id {
                ProgressView().controlSize(.small)
                    .accessibilityLabel("Waiting for your answer")
            } else {
                Button(step.status == .notAsked ? "Allow…" : "Open System Settings") {
                    Task { await ask(step, kind: kind) }
                }
                .maxPointerCursor()
                .controlSize(.small)
                .disabled(session.askingRowID != nil)
                .accessibilityLabel(
                    step.status == .notAsked
                        ? Text("Allow \(step.pane.label) access")
                        : Text("Open System Settings for \(step.pane.label)")
                )
                .accessibilityIdentifier("ask-\(step.id)")
            }
        } else if step.showsSettingsButton, let url = step.pane.settingsURL {
            HStack(spacing: 8) {
                // Full Disk Access names MaxAgent, inside the bundle:
                // one click shows it in Finder (task 870).
                if step.pane == .fullDiskAccess {
                    ShowMaxAgentInFinderButton(
                        accessibilityIdentifier: "permission-row-\(step.id)-show-agent"
                    )
                }
                Button("Open System Settings") {
                    openURL(url)
                }
                .maxPointerCursor()
                .controlSize(.small)
                .accessibilityLabel("Open System Settings for \(step.pane.label)")
                .accessibilityIdentifier("permission-row-\(step.id)-grant")
            }
        }
    }

    /// Asks for one grant, then opens its pane when the answer still
    /// needs a switch flipped there (or the ask could not run).
    private func ask(_ step: OnboardingStep, kind: PermissionRequestKind) async {
        let after = await session.ask(
            kind, bundleID: automationBundleID(forRowID: step.id), rowID: step.id
        )
        if permissionAskOpensSettings(kind: kind, statusAfterAsk: after),
            let url = step.pane.settingsURL
        {
            openURL(url)
        }
    }

    /// A row's title, with "Optional" after it when Done does not wait for it.
    private func titleLine(_ title: String, requirement: OnboardingRequirement) -> some View {
        HStack(spacing: 6) {
            Text(verbatim: title)
            if requirement == .optional {
                MaxTheme.text("Optional", style: .caption)
            }
        }
    }

    // MARK: - Dictation model

    private var dictationRow: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                MaxIcon.microphone.view(size: MaxTheme.Spacing.smallIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    titleLine(String(localized: "Dictation model"), requirement: .optional)
                    MaxTheme.verbatim(
                        "\(dictationLanguageName(stored: dictationLocale)) · "
                            + dictationModelStatusText(session.modelState),
                        style: .caption
                    )
                    .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
                Spacer(minLength: 12)
                DictationInstallButton(session: session)
            }
            if session.modelState == .downloading {
                ProgressView()
                    .progressViewStyle(.linear)
                    .accessibilityLabel("Downloading the dictation model")
            }
        }
        .accessibilityIdentifier("setup-dictation-row")
    }
}

/// "Install" while the model is missing, "Try again" after a failure.
struct DictationInstallButton: View {
    let session: OnboardingSession

    var body: some View {
        switch session.modelState {
        case .missing:
            Button("Install") {
                Task { await session.installDictationModel() }
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityLabel("Download the dictation model")
        case .failed:
            Button("Try again") {
                Task { await session.installDictationModel() }
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityLabel("Try the dictation model download again")
        case .unknown, .installed, .downloading:
            EmptyView()
        }
    }
}

/// True while the engine is still on its way, so the grants wait with a
/// spinner; after a failed install the install row says what went wrong.
func setupIsWaitingForEngine(_ stage: EngineInstallStage) -> Bool {
    switch stage {
    case .idle, .preparing, .starting, .awaitingApproval: return true
    case .ready, .development, .restored, .failed, .recoveryBlocked: return false
    }
}

/// The glyph of one grant, the same as in Settings → Permissions.
func setupGrantIcon(_ pane: PermissionPane) -> MaxIcon {
    switch pane {
    case .accessibility: return .hand
    case .screenRecording: return .monitor
    case .automation: return .zap
    case .contacts: return .list
    case .fullDiskAccess: return .chat
    case .inputMonitoring: return .zap
    case .calendar: return .calendar
    case .reminders: return .listChecks
    case .microphone: return .microphone
    }
}

/// The agent status dot's color: green while Max runs in the background,
/// amber while it waits for the owner. The glyph and words stay monochrome.
extension AgentStatus {
    var dotToken: MaxTheme.ColorToken {
        switch self {
        case .enabled: return .statusGreen
        case .requiresApproval, .notRegistered, .notFound: return .statusAmber
        }
    }
}
