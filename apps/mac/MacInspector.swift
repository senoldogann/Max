import MaxKit
import SwiftUI

/// The inspector of `docs/mac-design.md` step 4: the header (avatar,
/// name, connection state), the icon segment bar, then the chosen
/// segment — Activity, Approvals, Live view, Soul and Memory — all on
/// the window background so the three read as one place.
///
/// The root owns the frame around it: 420 pt pushing the column on wide
/// windows, overlaying with a scrim below ~900 pt. This view only draws
/// the panel and its close `x`; `Esc` and the toggles live with the root
/// and the rail. The edit pencil on the avatar stays hidden until
/// avatar editing exists (unbuilt parts stay hidden, `docs/design.md`).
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
    let chatSession: ChatSession
    let highlightedApprovalID: String?
    let onClose: () -> Void
    let onOpenApproval: (String) -> Void
    let onOpenConversation: (String) -> Void
    let onOpenSchedules: () -> Void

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

    /// The avatar large, the name bold under it, and the connection
    /// state in its token color. While this header shows, the status
    /// pill and the rail avatar's dot stand down (decision 3317).
    private var header: some View {
        ZStack(alignment: .topTrailing) {
            VStack(spacing: 6) {
                MacInspectorAvatar(session: chatSession)
                MaxTheme.verbatim("Max", style: .profileName)
                HStack(spacing: 6) {
                    Circle()
                        .fill(connectionState.dotToken.color)
                        .frame(width: 8, height: 8)
                        .accessibilityHidden(true)
                    MaxTheme.verbatim(
                        connectionState.title, style: .rowSubtitle,
                        color: connectionState.dotToken
                    )
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(connectionState.title)
                .accessibilityIdentifier("inspector-status")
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
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: 28, height: 28)
                .contentShape(Circle())
                .accessibilityHidden(true)
        }
        .buttonStyle(.plain)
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
                onOpenConversation: onOpenConversation,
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
                LivePanelView(
                    browser: live, desktop: desktop, choice: .browser,
                    chatBrowser: showsLiveBrowserCard(chatSession.transcript)
                        ? chatSession.liveBrowserModel : nil,
                    teachClient: client
                )
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.bottom, MaxTheme.Spacing.screenMargin)
                    .accessibilityIdentifier("inspector-live")
                    // The inspector's live view controls the run the
                    // open chat is following, like the chat card does.
                    .task(id: chatSession.runningRunID) {
                        chatSession.syncLiveControl(to: live)
                    }
            }
        case .memory:
            MemoryInspector(client: client)
        }
    }
}

extension MacConnectionState {
    /// The state in words, for the inspector header.
    var title: String {
        switch self {
        case .connected: return String(localized: "Connected")
        case .reconnecting: return String(localized: "Reconnecting…")
        case .notRunning: return String(localized: "Not running")
        }
    }
}

/// The header avatar in its own view: it reads the session's avatar
/// state here, so a run moving on redraws only the avatar, never the
/// panel. ~120 pt on the Mac, whatever Appearance asks the rail for.
private struct MacInspectorAvatar: View {
    let session: ChatSession
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        AvatarView(
            state: session.avatarState,
            size: 120,
            background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
            onReactionFinished: { state in session.reactionFinished(state) }
        )
        .accessibilityIdentifier(ChatMascotPlacement.inspector.accessibilityIdentifier)
    }
}

/// The inspector's icon segments in a capsule, the Mac form of the
/// iPhone profile's bar: the selected segment on a `surfaceMuted`
/// capsule, the others in `textSecondary`, each with its name as a
/// tooltip and spoken label, ⌥⌘1 to ⌥⌘4 in segment order, and the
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
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            // On the Mac the outline's capsule takes every click inside
            // it, so without this no segment could be picked.
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
    }

    private func segment(_ panel: InspectorPanel) -> some View {
        let isSelected = selection == panel
        return Button {
            if reduceMotion {
                selection = panel
            } else {
                withAnimation(.easeOut(duration: 0.15)) { selection = panel }
            }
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
                .frame(height: 32)
                .background {
                    if isSelected {
                        Capsule().fill(MaxTheme.ColorToken.surfaceMuted.color)
                    }
                }
                .overlay(alignment: .topTrailing) {
                    if panel == .approvals, approvalsBadge > 0 {
                        badge
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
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
