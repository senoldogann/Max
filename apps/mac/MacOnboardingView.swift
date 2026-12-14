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
            .keyboardShortcut(.cancelAction)
            .accessibilityHint("Closes the welcome window until Max opens again")
            Spacer()
            Button("Done") {
                dismissWindow(id: "onboarding")
            }
            .keyboardShortcut(.defaultAction)
            .disabled(!session.isComplete)
            .accessibilityHint("Turns on once Accessibility and Screen Recording are allowed")
        }
    }
}

/// Opens the welcome window at launch while the permissions Max needs are
/// missing, unless the window is kept closed from outside the app.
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
