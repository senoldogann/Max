import AppKit
import Combine
import MaxKit
import SwiftUI

/// The first-launch window: the background agent, the grants maxd needs, then
/// the dictation model.
///
/// It reads `GET /v1/permissions` again whenever Max becomes active, so a grant given
/// in System Settings shows without a restart.
struct MacOnboardingView: View {
    @Bindable var session: OnboardingSession
    @Bindable var agent: AgentRegistration
    let engineInstall: EngineInstallSession
    @AppStorage(onboardingDismissedKey) private var dismissed = false
    @Environment(\.dismissWindow) private var dismissWindow
    @Environment(\.openURL) private var openURL
    @AppStorage(dictationLocaleDefaultsKey) private var dictationLocale = "tr-TR"

    var body: some View {
        VStack(alignment: .leading, spacing: MaxTheme.Spacing.screenMargin) {
            header
            EngineInstallStatusView(session: engineInstall) { engineInstall.start(agent: agent) }
            backgroundAgent
            grants
            dictation
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(minWidth: 520, minHeight: 440)
        .task(id: engineInstall.isReady) { await session.refresh() }
        .onReceive(
            NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
        ) { _ in
            agent.refresh()
            engineInstall.startIfNeeded(agent: agent)
            Task { await session.refresh() }
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text("Finish setting up Max", style: .screenTitle)
            MaxTheme.text(
                "Max does its work through maxd, so macOS asks for these grants once.",
                style: .caption
            )
        }
        .accessibilityElement(children: .combine)
    }

    /// The background agent: its status, and the way to approve or register it.
    private var backgroundAgent: some View {
        HStack(alignment: .top, spacing: 10) {
            MaxIcon.circlePlay.image
                .frame(width: 16, height: 16)
                .foregroundStyle(agent.status.colorToken.color)
            VStack(alignment: .leading, spacing: 2) {
                Text("Start Max in the background")
                MaxTheme.verbatim(agent.status.detail, style: .caption)
                MaxTheme.verbatim(
                    agent.status.label, style: .caption, color: agent.status.colorToken
                )
                if let errorText = agent.errorText {
                    MaxTheme.verbatim(errorText, style: .caption, color: .destructive)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(
                "\(String(localized: "Start Max in the background")): \(agent.status.label)"
            )
            Spacer(minLength: 0)
            agentControl
        }
    }

    /// Approval happens in Login Items; a missing registration retries here.
    @ViewBuilder
    private var agentControl: some View {
        if agent.status.needsApproval {
            Button("Open System Settings") {
                agent.openLoginItemsSettings()
            }
            .accessibilityLabel("Open System Settings for Login Items")
        } else if agent.status.canRegister && (engineInstall.isReady || engineInstall.stage == .awaitingApproval) {
            Button("Start in the background") {
                agent.register()
                engineInstall.startIfNeeded(agent: agent)
            }
            .accessibilityLabel("Register the background agent")
        }
    }

    /// The grant rows, or one honest line when maxd does not answer.
    @ViewBuilder
    private var grants: some View {
        if let errorText = session.errorText {
            HStack(spacing: 8) {
                MaxIcon.alert.image
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                MaxTheme.verbatim(errorText, style: .caption, color: .destructive)
                Spacer(minLength: 0)
                Button("Try again") {
                    Task { await session.refresh() }
                }
                .accessibilityLabel("Try to read the grants again")
            }
            .accessibilityElement(children: .combine)
        } else if session.isLoading && session.steps.isEmpty {
            ProgressView("Checking the grants…")
                .accessibilityLabel("Checking the grants")
        } else {
            ForEach(session.steps.filter { $0.pane != nil }) { step in
                grantRow(step)
            }
        }
    }

    private func grantRow(_ step: OnboardingStep) -> some View {
        HStack(alignment: .top, spacing: 10) {
            MaxIcon.hand.image
                .frame(width: 16, height: 16)
                .foregroundStyle(step.state.colorToken.color)
            VStack(alignment: .leading, spacing: 2) {
                Text(step.title)
                MaxTheme.verbatim(step.detail, style: .caption)
                MaxTheme.verbatim(step.state.label, style: .caption, color: step.state.colorToken)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("\(step.title): \(step.state.label)")
            Spacer(minLength: 0)
            if let pane = step.pane, let url = pane.settingsURL {
                Button("Open System Settings") {
                    openURL(url)
                }
                .accessibilityLabel("Open System Settings for \(pane.label)")
            }
        }
    }

    /// The dictation model: install it here, with progress and the failure and its retry.
    private var dictation: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top, spacing: 10) {
                MaxIcon.microphone.image
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Dictation model")
                    MaxTheme.verbatim(
                        "\(dictationLanguageName(stored: dictationLocale)) · "
                            + dictationModelStatusText(session.modelState),
                        style: .caption
                    )
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel(
                    "Dictation model, \(dictationLanguageName(stored: dictationLocale)): "
                        + dictationModelStatusText(session.modelState)
                )
                Spacer(minLength: 0)
                installControl
            }
            if session.modelState == .downloading {
                ProgressView()
                    .progressViewStyle(.linear)
                    .accessibilityLabel("Downloading the dictation model")
            }
            if case .failed(let cause) = session.modelState {
                MaxTheme.verbatim(cause, style: .caption, color: .destructive)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// "Install" when the model is missing, "Try again" after a failure.
    @ViewBuilder
    private var installControl: some View {
        switch session.modelState {
        case .missing:
            Button("Install") {
                Task { await session.installDictationModel() }
            }
            .accessibilityLabel("Download the dictation model")
        case .failed:
            Button("Try again") {
                Task { await session.installDictationModel() }
            }
            .accessibilityLabel("Try the dictation model download again")
        case .unknown, .installed, .downloading:
            EmptyView()
        }
    }

    private var footer: some View {
        HStack {
            Button("Later") {
                dismissed = true
                dismissWindow(id: "onboarding")
            }
            .accessibilityHint("Stops the welcome window from opening at launch")
            Spacer()
            Button("Done") {
                dismissWindow(id: "onboarding")
            }
            .keyboardShortcut(.defaultAction)
            .disabled(!session.isComplete)
            .accessibilityHint("Enabled when every step is done")
        }
    }
}

/// Opens the onboarding window at launch while it is not complete and not dismissed.
struct OnboardingLauncher: ViewModifier {
    let session: OnboardingSession
    @AppStorage(onboardingDismissedKey) private var dismissed = false
    @Environment(\.openWindow) private var openWindow

    func body(content: Content) -> some View {
        content.task {
            await session.refresh()
            guard !dismissed, !session.isComplete else { return }
            openWindow(id: "onboarding")
        }
    }
}

/// The background agent's status color, from the design's tokens.
extension AgentStatus {
    var colorToken: MaxTheme.ColorToken {
        switch self {
        case .enabled: return .statusGreen
        case .requiresApproval: return .badgeYellow
        case .notRegistered, .notFound: return .destructive
        }
    }
}

/// One step's status color, from the design's tokens.
extension OnboardingStepState {
    var colorToken: MaxTheme.ColorToken {
        switch self {
        case .done: return .statusGreen
        case .missing: return .destructive
        case .notAsked: return .textSecondary
        }
    }
}
