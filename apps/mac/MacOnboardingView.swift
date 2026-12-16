import AppKit
import Combine
import MaxKit
import SwiftUI

/// The first-launch window: a short welcome, then the setup checklist
/// (running in the background, the macOS permissions, the dictation
/// model) and the iPhone access step as a grouped form, and Done once the
/// permissions Max needs are given.
///
/// It reads `GET /v1/permissions` again whenever Max becomes active, so a grant given
/// in System Settings shows without a restart. "Not now" closes it for this
/// launch only; Settings → Setup shows the same checklist at any time.
struct MacOnboardingView: View {
    @Bindable var session: OnboardingSession
    @Bindable var agent: AgentRegistration
    let loginItem: LoginItemRegistration
    let engineInstall: EngineInstallSession
    @Environment(\.dismissWindow) private var dismissWindow
    /// The "What should I call you?" question, once the engine can answer.
    @State private var ownerNotes: OwnerNotesSession?

    var body: some View {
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
            Divider()
            footer
                .padding(MaxTheme.Spacing.screenMargin)
        }
        .frame(minWidth: 520, minHeight: 480)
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

    /// Asks about the owner's name once the engine answers, and only while its
    /// notes are missing; a failed check leaves the window as it was.
    private func startOwnerNotes() async {
        if ownerNotes == nil, let client = try? MacConnection.localClient() {
            ownerNotes = OwnerNotesSession(client: client, defaults: .standard)
        }
        await ownerNotes?.start()
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            MaxTheme.text("Welcome to Max", style: .screenTitle)
            MaxTheme.text(
                "Max needs a few permissions to work on your Mac. You grant each one only once.",
                style: .rowSubtitle
            )
            .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }

    private var footer: some View {
        HStack {
            Button("Not now") {
                dismissWindow(id: "onboarding")
            }
            .maxPointerCursor()
            .keyboardShortcut(.cancelAction)
            .accessibilityHint("Closes the welcome window until Max opens again")
            Spacer()
            Button("Done") {
                dismissWindow(id: "onboarding")
            }
            .maxPointerCursor()
            .keyboardShortcut(.defaultAction)
            .disabled(!session.isComplete)
            .accessibilityHint("Turns on once Accessibility and Screen Recording are allowed")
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
