import AppKit
import Combine
import MaxKit
import SwiftUI

/// The first-launch window: a centered card in the settings language, with
/// Max's avatar and name, the setup checklist (running in the background,
/// the macOS permissions, the dictation model) and the iPhone access step as
/// grouped rows, and one filled pill to continue once the permissions Max
/// needs are given.
///
/// The states are unchanged from the grouped form: it reads
/// `GET /v1/permissions` again whenever Max becomes active, so a grant given
/// in System Settings shows without a restart. "Not now" closes it for this
/// launch only; Settings → Setup shows the same checklist at any time.
struct MacOnboardingView: View {
    @Bindable var session: OnboardingSession
    @Bindable var agent: AgentRegistration
    let loginItem: LoginItemRegistration
    let engineInstall: EngineInstallSession
    @Environment(\.dismissWindow) private var dismissWindow
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    /// The "What should I call you?" question, once the engine can answer.
    @State private var ownerNotes: OwnerNotesSession?

    var body: some View {
        ZStack {
            Color.black.opacity(MaxTheme.Shadow.modalScrimOpacity)
                .ignoresSafeArea()
            card
                .padding(24)
        }
        .frame(minWidth: 688, minHeight: 560)
        .task(id: setupCanReadGrants(engineInstall.stage)) {
            guard setupCanReadGrants(engineInstall.stage) else { return }
            await startOwnerNotes()
            await session.refresh()
        }
        .onReceive(
            NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
        ) { _ in
            agent.refresh()
            loginItem.refresh()
            engineInstall.startIfNeeded(agent: agent)
            guard setupCanReadGrants(engineInstall.stage) else { return }
            Task { await session.refresh() }
        }
    }

    /// The centered card (`docs/mac-design.md`, "Onboarding, offline and
    /// update screens"): settings language, radius 28, on `surface` with the
    /// modal shadow. The welcome window and its launcher keep their behavior.
    private var card: some View {
        VStack(spacing: 0) {
            Form {
                Section {
                    header
                }
                if let ownerNotes {
                    OwnerNotesSection(session: ownerNotes)
                }
                SetupChecklist(
                    session: session, agent: agent, loginItem: loginItem, engineInstall: engineInstall
                )
                if setupCanReadGrants(engineInstall.stage) {
                    MacOnboardingIPhoneAccess()
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            Divider()
            footer
                .padding(.horizontal, 20)
                .padding(.vertical, 14)
        }
        .frame(width: 640)
        .frame(maxHeight: .infinity)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.modal, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: MaxTheme.Radius.modal, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .shadow(
            color: .black.opacity(MaxTheme.Shadow.modalOpacity),
            radius: MaxTheme.Shadow.modalRadius, y: MaxTheme.Shadow.modalY
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("onboarding-card")
    }

    /// Asks about the owner's name once the engine answers, and only while its
    /// notes are missing; a failed check leaves the window as it was.
    private func startOwnerNotes() async {
        if ownerNotes == nil, let client = try? MacConnection.localClient() {
            ownerNotes = OwnerNotesSession(client: client, defaults: .standard)
        }
        await ownerNotes?.start()
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 14) {
            AvatarView(
                state: .idle, size: 64,
                background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                onReactionFinished: { _ in }
            )
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text("Welcome to Max", style: .screenTitle)
                MaxTheme.text(
                    "Max needs a few permissions to work on your Mac. You grant each one only once.",
                    style: .rowSubtitle
                )
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("onboarding-header")
    }

    private var footer: some View {
        HStack(spacing: 12) {
            Button("Not now") {
                dismissWindow(id: "onboarding")
            }
            .buttonStyle(MacSecondaryButtonStyle())
            .maxPointerCursor()
            .keyboardShortcut(.cancelAction)
            .accessibilityHint("Closes the welcome window until Max opens again")
            .accessibilityIdentifier("onboarding-not-now")
            Spacer()
            Button("Done") {
                dismissWindow(id: "onboarding")
            }
            .buttonStyle(MacPrimaryButtonStyle())
            .maxPointerCursor()
            .keyboardShortcut(.defaultAction)
            .disabled(!session.isComplete)
            .accessibilityHint("Turns on once Accessibility and Screen Recording are allowed")
            .accessibilityIdentifier("onboarding-done")
        }
    }
}

/// Opens the welcome window at launch once the engine can read the grants
/// and a required grant is still missing, unless the window is kept closed
/// from outside the app.
///
/// It waits for a serving engine like the welcome window and Settings →
/// Setup (`setupCanReadGrants`): before that maxd cannot answer, and a
/// missing read is not a missing grant. When the engine never starts, the
/// menu bar and the install progress already say so; the welcome window is
/// not the place for it. The window opens at most once, so a later stage
/// change cannot reopen it after the owner closed it with "Not now".
struct OnboardingLauncher: ViewModifier {
    let session: OnboardingSession
    let engineInstall: EngineInstallSession
    @AppStorage(onboardingDismissedKey) private var dismissed = false
    @Environment(\.openWindow) private var openWindow
    @State private var opened = false

    func body(content: Content) -> some View {
        content
            .task(id: setupCanReadGrants(engineInstall.stage)) {
                guard setupCanReadGrants(engineInstall.stage) else { return }
                await decide()
            }
            .onReceive(
                NotificationCenter.default.publisher(
                    for: NSApplication.didBecomeActiveNotification
                )
            ) { _ in
                guard setupCanReadGrants(engineInstall.stage) else { return }
                Task { await decide() }
            }
    }

    /// Reads the grants, then opens the window only when the read succeeded
    /// and shows a missing required grant. `permissions == nil` is "not read
    /// yet or the read failed", never "incomplete".
    @MainActor
    private func decide() async {
        guard setupCanReadGrants(engineInstall.stage) else { return }
        await session.refresh()
        let isComplete = session.permissions.map { _ in session.isComplete }
        guard !opened,
            shouldOpenOnboarding(
                stage: engineInstall.stage, isComplete: isComplete, dismissed: dismissed
            )
        else { return }
        opened = true
        openWindow(id: "onboarding")
    }
}
