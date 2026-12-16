import AppKit
import MaxKit
import SwiftUI

/// The menu bar window: the status line, the way into the app, and the kill switch.
///
/// The status itself is the app's own: `MaxStatusPoller` polls for the life of
/// the app, so the glyph in the bar shows idle, working or needs-you even with
/// no window and no menu open, and a run that finishes or waits is noticed
/// without opening anything. This panel only adds the routes into the app and
/// the kill switch, and refreshes the agent and install state while it is up.
struct MaxMenuBar: View {
    @Bindable var session: MaxStatusPoller
    @Bindable var agent: AgentRegistration
    let engineInstall: EngineInstallSession
    /// Opens the shared report window; a sheet inside this panel would
    /// lose clicks, so the report gets its own window.
    let reportCenter: MacReportCenter
    /// Opens the main window on the inspector's Approvals segment.
    let onOpenApprovals: () -> Void
    @Binding var showInspector: Bool
    /// Bumped for "Show live view"; the main window owns its segment.
    @Binding var liveViewRequestCount: Int

    @Environment(\.openWindow) private var openWindow
    /// True while the stop button asks before it stops. Inline, not a sheet:
    /// a sheet inside a `MenuBarExtra` panel loses a mouse click when the
    /// panel resigns, and the kill switch must work with one click.
    @State private var isConfirmingStop = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            statusLine
            // The run line's phase word (task 617).
            if let phase = menuBarRunPhase(activeRuns: session.runs, needsYou: session.needsYou) {
                MaxTheme.verbatim(phase.title, style: .caption, color: .textSecondary)
                    .accessibilityIdentifier("menu-bar-run-phase-\(phase.accessibilityToken)")
            }
            if agent.status != .enabled {
                agentWarning
            }
            EngineInstallStatusView(session: engineInstall) { engineInstall.retry(agent: agent) }
            Divider()
            VStack(alignment: .leading, spacing: 2) {
                if session.needsYou > 0 {
                    Button(action: onOpenApprovals) {
                        menuRowLabel(approvalsTitle, icon: .shieldCheck)
                    }
                    .accessibilityIdentifier("menu-bar-approvals")
                }
                Button {
                    openMainWindow()
                } label: {
                    menuRowLabel("Open Max", icon: .appWindow)
                }
                Button {
                    liveViewRequestCount += 1
                    showInspector = true
                    openMainWindow()
                } label: {
                    menuRowLabel("Show live view", icon: .panelRight)
                }
                Button {
                    openWindow.openReport(center: reportCenter)
                } label: {
                    menuRowLabel("Report a Problem…", icon: .reportProblem)
                }
                .accessibilityIdentifier("menu-bar-report-problem")
            }
            .buttonStyle(MenuRowButtonStyle())
            Divider()
            stopControl
            if let resultText = session.resultText {
                MaxTheme.verbatim(resultText, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("menu-bar-result")
            }
        }
        .padding(12)
        .frame(width: 280, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: 16, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("menu-bar-panel")
        .task { await refreshBackgroundState() }
        // A new opening starts with no stop line: a stop that finished after
        // the last close must not greet the owner here.
        .onAppear { session.panelOpened() }
        .onDisappear { session.panelClosed() }
    }

    /// "Stop everything" asks inside the panel: the first click opens the
    /// question, "Stop" sends the call and "Cancel" closes the question.
    @ViewBuilder
    private var stopControl: some View {
        if isConfirmingStop {
            VStack(alignment: .leading, spacing: 8) {
                MaxTheme.verbatim(
                    stopEverythingQuestion(count: session.runs.count),
                    style: .caption, color: .textPrimary
                )
                HStack(spacing: 8) {
                    Button("Cancel") {
                        isConfirmingStop = false
                    }
                    .buttonStyle(MacSecondaryButtonStyle())
                    .maxPointerCursor()
                    .keyboardShortcut(.cancelAction)
                    .accessibilityIdentifier("menu-bar-stop-cancel")
                    Button("Stop", role: .destructive) {
                        isConfirmingStop = false
                        Task { await session.stopEverything() }
                    }
                    .maxPointerCursor()
                    // `role: .destructive` does not tint a bordered button on the Mac.
                    .tint(destructiveButtonTint.color)
                    .accessibilityIdentifier("menu-bar-stop-confirm")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .contain)
        } else {
            Button {
                isConfirmingStop = true
            } label: {
                menuRowLabel("Stop everything", icon: .alert)
            }
            .buttonStyle(MenuRowButtonStyle(isDestructive: true))
            .disabled(session.runs.isEmpty || session.isStopping)
            .help("Stops every task in flight, after one confirmation")
            .accessibilityIdentifier("menu-bar-stop")
        }
    }

    /// The pending-approvals row: opens the inspector on its Approvals segment.
    private var approvalsTitle: LocalizedStringResource {
        "Max, \(session.needsYou) approvals waiting"
    }

    /// The status in words, the glyph monochrome with its status dot.
    private var statusLine: some View {
        HStack(spacing: 8) {
            session.status.icon.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .overlay(alignment: .bottomTrailing) {
                    if let dot = session.status.statusDot {
                        Circle()
                            .fill(dot.color)
                            .frame(width: 6, height: 6)
                            .offset(x: 2, y: 2)
                    }
                }
            MaxTheme.verbatim(session.status.title, style: .rowTitle)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(session.status.title)
        .accessibilityIdentifier("menu-bar-status-\(session.status.accessibilityToken)")
    }

    /// Shown only while Max does not run in the background, with the one
    /// way to fix it: approve it in Login Items, or register it again.
    private var agentWarning: some View {
        HStack(spacing: 8) {
            MaxIcon.circlePlay.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .overlay(alignment: .bottomTrailing) {
                    Circle()
                        .fill(agent.status.dotToken.color)
                        .frame(width: 6, height: 6)
                        .offset(x: 2, y: 2)
                }
                .accessibilityHidden(true)
            MaxTheme.text("Not running in the background", style: .caption, color: .textPrimary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            Button("Fix") {
                if agent.status.needsApproval {
                    agent.openLoginItemsSettings()
                } else {
                    agent.register()
                    engineInstall.startIfNeeded(agent: agent)
                }
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityLabel("Start Max in the background")
        }
    }

    private func menuRowLabel(_ title: LocalizedStringResource, icon: MaxIcon) -> some View {
        Label {
            Text(title)
        } icon: {
            icon.view(size: 24)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Keeps the agent and install rows current while the panel is open, then
    /// stops when the panel goes away. The runs and approvals come from the
    /// app's poller, not from here.
    private func refreshBackgroundState() async {
        while !Task.isCancelled {
            agent.refresh()
            engineInstall.startIfNeeded(agent: agent)
            try? await Task.sleep(for: .seconds(3))
        }
    }

    private func openMainWindow() {
        openWindow.openMaxMainWindow()
    }
}

/// A menu-like row in the menu bar panel: no bezel, a 24 pt icon, a quiet
/// fill under the pointer, and a 32 pt minimum height.
struct MenuRowButtonStyle: ButtonStyle {
    var isDestructive = false

    func makeBody(configuration: Configuration) -> some View {
        MenuRow(configuration: configuration, isDestructive: isDestructive)
    }

    private struct MenuRow: View {
        let configuration: ButtonStyleConfiguration
        let isDestructive: Bool
        @State private var isHovered = false

        var body: some View {
            configuration.label
                .foregroundStyle(
                    (isDestructive
                        ? MaxTheme.ColorToken.destructiveText
                        : MaxTheme.ColorToken.textPrimary
                    ).color
                )
                .padding(.horizontal, 8)
                .frame(minHeight: 32)
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color
                        .opacity(isHovered || configuration.isPressed ? 1 : 0),
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.rowHover / 2, style: .continuous)
                )
                .contentShape(Rectangle())
                .onHover { isHovered = $0 }
                .maxPointerCursor()
        }
    }
}
