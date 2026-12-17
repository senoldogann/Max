import MaxKit
import SwiftUI

/// The inspector of `docs/mac-design.md` step 4: the header (name,
/// rename pencil, connection state only when something is wrong), the
/// icon segment bar, then the chosen
/// segment — Activity, Approvals, Live view, Soul and Memory, Library — all on
/// the window background so the three read as one place.
///
/// The root owns the frame around it: 420 pt until the owner drags its
/// edge (task 797), pushing the column on wide windows, overlaying with
/// a scrim below 934 pt; the segments reflow to the width. This view only draws
/// the panel and its close `x`; `Esc` and the toggles live with the root
/// and the rail. While the panel is open over the chat, the large
/// mascot sits in the header above the name (owner, 2026-12-16
/// 21:38, task 897); the header's pencil opens the Memory segment
/// to rename.
struct MacInspector: View {
    @Binding var panel: InspectorPanel
    /// A hidden inspector keeps its content alive in some frames, so
    /// the live panel exists only while shown: closing must stop both
    /// streams.
    let isShown: Bool
    let connectionState: MacConnectionState
    /// Approvals waiting whose card is not on screen: the Approvals
    /// segment's badge, so the count shows in one place at a time
    /// (decision 3319).
    let approvalsBadge: Int
    let live: LiveViewModel
    let desktop: DesktopLiveViewModel
    let client: MaxClient
    let activitySession: ActivitySession?
    let schedulesSession: SchedulesSession?
    let approvalsSession: ApprovalsSession?
    let librarySession: LibrarySession?
    /// The root's Soul and Memory sessions; nil before the first
    /// connect builds them.
    let memoryDocuments: MemoryDocumentsSession?
    let chatSession: ChatSession
    /// Whether the header carries the large mascot: while the panel
    /// is open over the chat (task 897). Off the chat the rail
    /// mascot is the one, so the header shows none.
    let showsMascot: Bool
    let highlightedApprovalID: String?
    let onClose: () -> Void
    let onOpenApproval: (String) -> Void
    /// Conversation id, and the library target when a library
    /// item named it (tasks 914, 951); nil for any other open.
    let onOpenConversation: (String, LibraryChatTarget?) -> Void
    let onOpenSchedules: () -> Void
    /// Where "Expand" hands the streams for the separate viewer window.
    let viewerState: LiveViewerWindowState

    @Environment(\.openWindow) private var openWindow
    /// Which stream the live panel shows and whether the owner asked
    /// for it; the status line and buttons under it name this one, and
    /// the viewer window opens on it.
    @State private var liveSelection = LivePanelSelection(choice: .browser)

    var body: some View {
        VStack(spacing: 0) {
            header
            MacInspectorSegments(selection: $panel, approvalsBadge: approvalsBadge)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.top, 16)
                .padding(.bottom, 12)
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        }
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityIdentifier("inspector-panel")
    }

    /// The mascot above the name while the panel is open over the
    /// chat (task 897), the name bold with its rename pencil, and
    /// the connection state only when something is wrong (task 854):
    /// connected says nothing. The pencil opens the Memory segment,
    /// where renaming lives. While this header shows, the status
    /// pill and the rail avatar's dot stand down (decision 3317).
    private var header: some View {
        ZStack(alignment: .topTrailing) {
            VStack(spacing: 6) {
                if showsMascot {
                    MacInspectorMascot(session: chatSession)
                        .transition(.opacity)
                }
                HStack(spacing: 6) {
                    MaxTheme.verbatim("Max", style: .profileName)
                    Button {
                        panel = .memory
                    } label: {
                        MaxIcon.pencil.view(size: 14)
                            .frame(width: 28, height: 28)
                            .accessibilityHidden(true)
                    }
                    .buttonStyle(MaxIconButtonStyle.quiet)
                    .help(Text("Rename"))
                    .accessibilityLabel(Text("Rename"))
                    .accessibilityIdentifier("inspector-rename")
                }
                if connectionState != .connected {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(connectionState.dotToken.color)
                            .frame(width: 8, height: 8)
                            .accessibilityHidden(true)
                        MaxTheme.verbatim(
                            connectionState.title, style: .rowSubtitle,
                            color: .textSecondary
                        )
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(connectionState.title)
                    .accessibilityIdentifier("inspector-status")
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.top, 20)
            closeButton
                .padding(.top, 12)
                .padding(.trailing, 12)
        }
        .accessibilityIdentifier("inspector-header")
    }

    private var closeButton: some View {
        Button(action: onClose) {
            MaxIcon.close.view(size: 16)
                .frame(width: 28, height: 28)
                .accessibilityHidden(true)
        }
        .buttonStyle(MaxIconButtonStyle.quiet)
        .help(Text("Hide panel"))
        .accessibilityLabel(Text("Hide panel"))
        .accessibilityIdentifier("inspector-close")
    }

    /// The approval whose card is on screen in the open chat, if any:
    /// the Approvals segment stands down for it (decision 3319), unless
    /// the panel was opened on it by name.
    private var onScreenApprovalID: String? {
        guard chatSession.pendingCardVisible else { return nil }
        return chatSession.transcript.pendingApproval?.id
    }

    @ViewBuilder
    private var content: some View {
        switch panel {
        case .activity:
            MacInspectorActivity(
                activitySession: activitySession,
                schedulesSession: schedulesSession,
                onOpenApproval: onOpenApproval,
                onOpenConversation: { onOpenConversation($0, nil) },
                onOpenSchedules: onOpenSchedules
            )
        case .approvals:
            if let approvalsSession {
                ApprovalsInspector(
                    session: approvalsSession,
                    chatSession: chatSession,
                    highlightedApprovalID: highlightedApprovalID,
                    onScreenApprovalID: onScreenApprovalID
                )
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        case .live:
            if isShown {
                livePanel
            }
        case .library:
            if let librarySession {
                LibraryScreen(session: librarySession) { target in
                    onOpenConversation(target.conversationID, target)
                }
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        case .memory:
            if let memoryDocuments {
                MemoryInspector(documents: memoryDocuments, client: client)
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    /// The "Live view" panel: the picture, its status line under it
    /// ("Live · HD · example.com", or "You have control" while the owner
    /// holds the run), then the control capsule and "Expand", then the
    /// browser lesson controls. A double click on the picture expands too. While this panel shows, the
    /// in-chat live card hides, so the picture never shows twice.
    private var livePanel: some View {
        // Scrolls like the other segments (minimum-height overflow).
        ScrollView { liveContent }
        .accessibilityIdentifier("inspector-live")
        // The inspector's live view controls the run the
        // open chat is following, like the chat card does.
        .task(id: chatSession.runningRunID) {
            chatSession.syncLiveControl(to: live)
        }
        // Leaving Live view stops any stream the inspector opened; coming
        // back starts nothing until the owner asks again.
        .onDisappear { liveSelection.close() }
    }

    private var liveContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            LivePanelView(
                browser: live, desktop: desktop, selection: $liveSelection,
                chatBrowser: chatBrowser,
                showsCaptionAndControls: false, onExpand: expand
            )
            // Before the owner asks for a picture there is nothing live
            // to describe or hold: the panel's own button asks for it.
            if livePresentation != .preview {
                MaxTheme.verbatim(liveStatusText, style: .caption)
                    .accessibilityIdentifier("live-status-line")
                HStack(spacing: 8) {
                    controlButton
                    Button("Expand") { expand() }
                        .buttonStyle(MacSecondaryButtonStyle())
                        .accessibilityIdentifier("live-expand")
                    Spacer(minLength: 0)
                }
                if let error = shownBrowser.controlErrorMessage {
                    MaxTheme.verbatim(error, style: .caption)
                        .accessibilityIdentifier("live-control-error")
                }
            }
            // Teaching is an explicit action in its own tab; entering Live
            // or changing its picker must not subscribe to a browser stream.
            if liveSelection.choice == .browser {
                BrowserTeachView(client: client)
            }
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.bottom, MaxTheme.Spacing.screenMargin)
    }

    /// The open chat's browser, lent to the panel while its run browses:
    /// the chat already owns that stream, so the panel adds no viewer.
    private var chatBrowser: LiveViewModel? {
        showsLiveBrowserCard(chatSession.transcript) ? chatSession.liveBrowserModel : nil
    }

    /// What the panel shows now: nothing yet, the inspector's own browser
    /// stream, the chat's lent one, or the desktop.
    private var livePresentation: LivePanelSelection.Presentation {
        liveSelection.presentation(hasChatBrowser: chatBrowser != nil)
    }

    /// The browser model behind the picture: the chat's while it lends
    /// one, so the status line and the control name the frame on screen.
    private var shownBrowser: LiveViewModel {
        livePresentation == .chatBrowser ? chatBrowser ?? live : live
    }

    /// The status line's words for the picked stream, from its real
    /// state: "Live" only while frames arrive, otherwise what the stream
    /// is doing (waiting, idle, ended, failed). The desktop has no site
    /// and no owner control; its line is the live picture's alone.
    private var liveStatusText: String {
        switch liveSelection.choice {
        case .browser:
            let browser = shownBrowser
            let state = browserPictureState(
                display: browser.browserState.display, failed: browser.errorMessage != nil
            )
            return liveStatusLine(
                state: state,
                live: String(localized: "Live"),
                stateText: livePictureStateText(state, choice: .browser),
                frameWidth: browser.latestFrame?.width,
                site: chatSession.transcript.browserHost,
                youHaveControl: browser.canSendInput
                    ? String(localized: "You have control") : nil
            )
        case .desktop:
            let state = desktopPictureState(
                failed: desktop.errorMessage != nil, isReconnecting: desktop.isReconnecting,
                isStreaming: desktop.isStreaming,
                hasFrame: desktop.latestFrameDate != nil, viewerCount: desktop.viewerCount
            )
            return liveStatusLine(
                state: state,
                live: String(localized: "Live"),
                stateText: livePictureStateText(state, choice: .desktop),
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
        let browser = shownBrowser
        if liveSelection.choice == .browser, browser.canTakeControl {
            Button("Take control") {
                Task { await browser.takeControl(finishStep: false) }
            }
            .buttonStyle(MacPrimaryButtonStyle())
            .accessibilityIdentifier("live-take-control")
        } else if liveSelection.choice == .browser, browser.canSendInput {
            Button("Hand back") {
                Task { await browser.handBack() }
            }
            .buttonStyle(MacPrimaryButtonStyle())
            .accessibilityIdentifier("live-hand-back")
        }
    }

    /// Opens the separate viewer window on the stream being watched: the
    /// chat's lent browser when that is the picture, so no second
    /// subscription opens for the same frame.
    private func expand() {
        viewerState.present(
            browser: shownBrowser, desktop: desktop, chatSession: chatSession,
            choice: liveSelection.choice
        )
        openWindow(id: LiveViewerWindowState.windowID)
    }

}

extension MacConnectionState {
    /// The state in words, for the inspector header. Connected is
    /// never shown (task 854), so it has no words.
    var title: String {
        switch self {
        case .connected: return ""
        case .reconnecting: return String(localized: "Reconnecting…")
        case .notRunning: return String(localized: "Not running")
        }
    }
}

/// The inspector's icon segments in a glass capsule, the Mac form of the
/// iPhone profile's bar: the selected segment on the soft glass
/// selection pill inside the glass, the others in `textSecondary`, each with its name as a
/// tooltip and spoken label, ⌥⌘1 to ⌥⌘5 in segment order, and the
/// waiting count badged on Approvals.
struct MacInspectorSegments: View {
    @Binding var selection: InspectorPanel
    let approvalsBadge: Int
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 2) {
            ForEach(InspectorPanel.allCases) { panel in
                segment(panel)
            }
        }
        .padding(3)
        .maxGlassSurface(Capsule(), interactive: false)
    }

    private func segment(_ panel: InspectorPanel) -> some View {
        let isSelected = selection == panel
        return Button {
            if reduceMotion {
                selection = panel
            } else {
                withAnimation(MaxStateGlass.selectionAnimation) { selection = panel }
            }
        } label: {
            panel.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.tileIconSize, height: MaxTheme.Spacing.tileIconSize)
                .foregroundStyle(
                    isSelected
                        ? MaxTheme.ColorToken.textPrimary.color
                        : MaxTheme.ColorToken.textSecondary.color
                )
                .frame(maxWidth: .infinity)
                .frame(height: 32)
                .maxSegmentSelection(selected: isSelected)
                .overlay(alignment: .topTrailing) {
                    if panel == .approvals, approvalsBadge > 0 {
                        badge
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .keyboardShortcut(panel.shortcut, modifiers: [.command, .option])
        .help(Text(verbatim: panel.title))
        .accessibilityLabel(label(for: panel))
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("inspector-segment-\(panel.rawValue)")
    }

    private var badge: some View {
        MaxTheme.verbatim("\(approvalsBadge)", style: .caption, color: .onBadge)
            .padding(.horizontal, 5)
            .frame(minWidth: 18, minHeight: 18)
            .background(MaxTheme.ColorToken.badgeYellow.color, in: Capsule())
            .offset(x: -2, y: -6)
            .accessibilityHidden(true)
    }

    /// The segment's name, with the waiting count on Approvals so
    /// VoiceOver hears what the badge shows.
    private func label(for panel: InspectorPanel) -> String {
        guard panel == .approvals, approvalsBadge > 0 else { return panel.title }
        return String(localized: "\(panel.title), \(approvalsBadge) approvals waiting")
    }
}
