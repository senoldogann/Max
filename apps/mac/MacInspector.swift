import MaxKit
import SwiftUI

/// The chat's inspector: the segmented bar that picks a panel, then that
/// panel, all on the window background so the three read as one place.
///
/// The bar replaces the toolbar's per-panel buttons; the toolbar keeps one
/// toggle for the whole inspector.
struct MacInspector: View {
    @Binding var panel: InspectorPanel
    /// A hidden inspector keeps its content alive, so the live panel exists
    /// only while shown: closing must stop both streams.
    let isShown: Bool
    let live: LiveViewModel
    let desktop: DesktopLiveViewModel
    let client: MaxClient
    let approvalsSession: ApprovalsSession?
    let chatSession: ChatSession
    let highlightedApprovalID: String?
    /// Where "Expand" hands the streams for the separate viewer window.
    let viewerState: LiveViewerWindowState

    @Environment(\.openWindow) private var openWindow
    /// Which stream the live panel shows; the status line and buttons
    /// under it name this one, and the viewer window opens on it.
    @State private var liveChoice: LiveStreamChoice = .browser

    var body: some View {
        VStack(spacing: 0) {
            MacInspectorSegments(selection: $panel)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, 12)
                .padding(.bottom, 12)
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .background(MaxTheme.ColorToken.background.color)
    }

    @ViewBuilder
    private var content: some View {
        switch panel {
        case .live:
            if isShown {
                livePanel
            }
        case .memory:
            MemoryInspector(client: client)
        case .approvals:
            if let approvalsSession {
                ApprovalsInspector(
                    session: approvalsSession,
                    chatSession: chatSession,
                    highlightedApprovalID: highlightedApprovalID
                )
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    /// The "Live view" panel: the picture, its status line under it
    /// ("Live · HD · example.com", or "You have control" while the owner
    /// holds the run), then the control capsule and "Expand". A double
    /// click on the picture expands too. While this panel shows, the
    /// in-chat live card hides, so the picture never shows twice.
    private var livePanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            LivePanelView(
                browser: live, desktop: desktop, choice: $liveChoice,
                showsCaptionAndControls: false, onExpand: expand
            )
            MaxTheme.verbatim(liveStatusText, style: .caption)
                .accessibilityIdentifier("live-status-line")
            HStack(spacing: 8) {
                controlButton
                Button("Expand") { expand() }
                    .buttonStyle(MacSecondaryButtonStyle())
                    .accessibilityIdentifier("live-expand")
                Spacer(minLength: 0)
            }
            if let error = live.controlErrorMessage {
                MaxTheme.verbatim(error, style: .caption)
                    .accessibilityIdentifier("live-control-error")
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.bottom, MaxTheme.Spacing.screenMargin)
        // The inspector's live view controls the run the
        // open chat is following, like the chat card does.
        .task(id: chatSession.runningRunID) {
            chatSession.syncLiveControl(to: live)
        }
    }

    /// The status line's words for the picked stream. The desktop has no
    /// site and no owner control; its line is the live picture's alone.
    private var liveStatusText: String {
        switch liveChoice {
        case .browser:
            return liveStatusLine(
                live: String(localized: "Live"),
                frameWidth: live.latestFrame?.width,
                site: chatSession.transcript.browserHost,
                youHaveControl: live.canSendInput
                    ? String(localized: "You have control") : nil
            )
        case .desktop:
            return liveStatusLine(
                live: String(localized: "Live"),
                frameWidth: desktop.streamSize.map { Int($0.width) },
                site: nil,
                youHaveControl: nil
            )
        }
    }

    /// "Take control" / "Hand back" as the 28 pt accent capsule, while the
    /// browser stream is picked and the engine takes the owner's input.
    /// Nothing when there is no run to hold: the status line already says
    /// what the picture is.
    @ViewBuilder
    private var controlButton: some View {
        if liveChoice == .browser, live.canTakeControl {
            Button("Take control") {
                Task { await live.takeControl(finishStep: false) }
            }
            .buttonStyle(MacPrimaryButtonStyle())
            .accessibilityIdentifier("live-take-control")
        } else if liveChoice == .browser, live.canSendInput {
            Button("Hand back") {
                Task { await live.handBack() }
            }
            .buttonStyle(MacPrimaryButtonStyle())
            .accessibilityIdentifier("live-hand-back")
        }
    }

    /// Opens the separate viewer window on the stream being watched.
    private func expand() {
        viewerState.present(
            browser: live, desktop: desktop, chatSession: chatSession, choice: liveChoice
        )
        openWindow(id: LiveViewerWindowState.windowID)
    }
}

/// The inspector's icon segments in a capsule, the Mac form of the iPhone
/// profile's bar: the selected segment on a `surfaceMuted` capsule, the
/// others in `textSecondary`, each with its name as a tooltip, a VoiceOver
/// label, and an ⌥⌘1–3 shortcut in bar order (decision 3319).
struct MacInspectorSegments: View {
    @Binding var selection: InspectorPanel

    var body: some View {
        HStack(spacing: 2) {
            ForEach(Array(InspectorPanel.allCases.enumerated()), id: \.element) { index, panel in
                segment(panel, shortcutNumber: index + 1)
            }
        }
        .padding(3)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            // On the Mac the outline's capsule takes every click inside it,
            // so without this no segment could be picked.
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
    }

    private func segment(_ panel: InspectorPanel, shortcutNumber: Int) -> some View {
        let isSelected = selection == panel
        return Button {
            selection = panel
        } label: {
            panel.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 18, height: 18)
                .foregroundStyle(
                    isSelected
                        ? MaxTheme.ColorToken.textPrimary.color
                        : MaxTheme.ColorToken.textSecondary.color
                )
                .frame(maxWidth: .infinity)
                .frame(height: 28)
                .background {
                    if isSelected {
                        Capsule().fill(MaxTheme.ColorToken.surfaceMuted.color)
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .keyboardShortcut(
            KeyEquivalent(Character("\(shortcutNumber)")), modifiers: [.command, .option]
        )
        .help(Text(verbatim: "\(panel.title) (⌥⌘\(shortcutNumber))"))
        .accessibilityLabel(panel.title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("inspector-segment-\(panel.rawValue)")
    }
}
