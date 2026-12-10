import AppKit
import MaxKit
import SwiftUI

/// The menu bar window: the status line, the way into the app, and the kill switch.
///
/// While the window is open it polls `GET /v1/runs/active` every 3 s. The task
/// starts when the view appears and is cancelled when the window closes, so a
/// closed menu sends no traffic; that is why this polls instead of running a
/// timer for the life of the app.
struct MaxMenuBar: View {
    @Bindable var session: MenuBarSession
    @Bindable var agent: AgentRegistration
    let engineInstall: EngineInstallSession
    @Binding var showInspector: Bool
    @Binding var inspectorPanel: InspectorPanel

    @Environment(\.openWindow) private var openWindow
    /// True while the stop button asks before it stops. Inline, not a sheet:
    /// a sheet inside a `MenuBarExtra` panel loses a mouse click when the
    /// panel resigns, and the kill switch must work with one click.
    @State private var isConfirmingStop = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            statusLine
            agentLine
            EngineInstallStatusView(session: engineInstall) { engineInstall.retry(agent: agent) }
            if let errorText = session.errorText {
                MaxTheme.verbatim(errorText, style: .caption, color: .destructive)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            Button {
                openMainWindow()
            } label: {
                Label("Open Max", systemImage: "macwindow")
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Button {
                inspectorPanel = .live
                showInspector = true
                openMainWindow()
            } label: {
                Label("Show live view", systemImage: "sidebar.trailing")
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            stopControl
            if let resultText = session.resultText {
                MaxTheme.verbatim(resultText, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(width: 260, alignment: .leading)
        .task { await poll() }
    }

    /// "Stop everything" asks inside the panel: the first click opens the
    /// question, "Stop" sends the call and "Cancel" closes the question.
    @ViewBuilder
    private var stopControl: some View {
        if isConfirmingStop {
            VStack(alignment: .leading, spacing: 6) {
                MaxTheme.verbatim(
                    stopEverythingQuestion(count: session.status.runCount),
                    style: .caption
                )
                HStack(spacing: 8) {
                    Button("Cancel") {
                        isConfirmingStop = false
                    }
                    .keyboardShortcut(.cancelAction)
                    Button("Stop", role: .destructive) {
                        isConfirmingStop = false
                        Task { await session.stopEverything() }
                    }
                    // `role: .destructive` does not tint a bordered button on the Mac.
                    .tint(destructiveButtonTint.color)
                    .keyboardShortcut(.defaultAction)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .contain)
        } else {
            Button("Stop everything", role: .destructive) {
                isConfirmingStop = true
            }
            // `role: .destructive` does not tint a bordered button on the Mac.
            .tint(destructiveButtonTint.color)
            .disabled(!session.status.hasRuns || session.isStopping)
            .help("Stops every run in flight, after one confirmation")
        }
    }

    private var statusLine: some View {
        HStack(spacing: 8) {
            session.status.icon.image
                .frame(width: 16, height: 16)
                .foregroundStyle(session.status.tint.color)
            MaxTheme.verbatim(session.status.title, style: .rowTitle, color: session.status.tint)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(session.status.title)
    }

    /// The background agent's status, under the run status.
    private var agentLine: some View {
        HStack(spacing: 8) {
            MaxIcon.circlePlay.image
                .frame(width: 16, height: 16)
                .foregroundStyle(agent.status.colorToken.color)
            MaxTheme.text("Background agent", style: .caption)
            Spacer(minLength: 0)
            MaxTheme.verbatim(
                agent.status.label, style: .caption, color: agent.status.colorToken
            )
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(
            "\(String(localized: "Background agent")): \(agent.status.label)"
        )
    }

    /// Polls while the window is open, then stops when the view goes away.
    private func poll() async {
        while !Task.isCancelled {
            agent.refresh()
            engineInstall.startIfNeeded(agent: agent)
            await session.refresh()
            try? await Task.sleep(for: .seconds(3))
        }
    }

    private func openMainWindow() {
        openWindow(id: "main")
        NSApp.activate()
    }
}
