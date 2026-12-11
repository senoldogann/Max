import SwiftUI
import MaxKit

/// The profile sheet: the close circle, the avatar, the name and the
/// connection status, and the five-segment bar. Every segment runs on the
/// connection's client, or shows why there is no connection; Approvals also
/// reads the open chat from `chatSession` for its ask-first switch. The header
/// stays fixed so those screens scroll themselves instead of nesting inside
/// the sheet's scroll view.
struct ProfileSheet: View {

    let avatarState: AvatarState
    let connection: IOSConnection
    let chatSession: ChatSession?
    /// Opens one conversation from an activity row: the sheet closes first, so
    /// the chat comes up on the screen the feed uses too.
    let onOpenConversation: (String) -> Void
    /// The way back the root built for this connection, so the segments
    /// offer the same button as the main screen instead of deciding
    /// again; nil while unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    @Environment(\.dismiss) private var dismiss
    @State private var segment: ProfileSegmentedBar.Segment
    @State private var activitySession: ActivitySession?
    @State private var schedulesSession: SchedulesSession?
    @State private var approvalsSession: ApprovalsSession?

    init(
        avatarState: AvatarState,
        connection: IOSConnection,
        chatSession: ChatSession?,
        initialSegment: ProfileSegmentedBar.Segment,
        onOpenConversation: @escaping (String) -> Void,
        unavailableButton: IOSUnavailableButton?
    ) {
        self.avatarState = avatarState
        self.connection = connection
        self.chatSession = chatSession
        self.onOpenConversation = onOpenConversation
        self.unavailableButton = unavailableButton
        _segment = State(initialValue: initialSegment)
        let sessions = Self.sessions(for: connection)
        _activitySession = State(initialValue: sessions.activity)
        _schedulesSession = State(initialValue: sessions.schedules)
        _approvalsSession = State(initialValue: sessions.approvals)
    }

    /// The sessions for one connection: fresh clients while connected,
    /// none without one.
    private static func sessions(for connection: IOSConnection) -> (
        activity: ActivitySession?, schedules: SchedulesSession?,
        approvals: ApprovalsSession?
    ) {
        guard case .connected(let client, _) = connection else {
            return (nil, nil, nil)
        }
        return (
            ActivitySession(client: client, limit: 50),
            SchedulesSession(client: client),
            ApprovalsSession(client: client)
        )
    }

    /// Rebuilds the sessions when the connection's client changes, so a
    /// reconnect tapped in the sheet loads the segments on the live
    /// client, and losing the connection drops them back to the
    /// unavailable view with its way back.
    private func rebuildSessions() {
        let sessions = Self.sessions(for: connection)
        activitySession = sessions.activity
        schedulesSession = sessions.schedules
        approvalsSession = sessions.approvals
    }

    var body: some View {
        VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
            VStack(alignment: .leading, spacing: 16) {
                topBar
                identity
                ProfileSegmentedBar(selection: $segment)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, MaxTheme.Spacing.screenMargin)
            segmentContent
        }
        .background(MaxTheme.ColorToken.background.color)
        .onChange(of: connection.token) { _, _ in rebuildSessions() }
    }

    /// The avatar sits in the same row as the close circle, level with it,
    /// as in the reference. A clear 44 pt frame balances the close circle
    /// so the avatar stays centered.
    private var topBar: some View {
        HStack {
            CircleIconButton(icon: .close, label: String(localized: "Close the profile"), diameter: 44) {
                dismiss()
            }
            Spacer()
            avatar
            Spacer()
            Color.clear.frame(width: 44, height: 44)
        }
    }

    private var identity: some View {
        VStack(spacing: 6) {
            MaxTheme.text("Max", style: .profileHeaderName)
            connectionStatus
        }
        .frame(maxWidth: .infinity)
    }

    private var avatar: some View {
        AvatarView(state: avatarState, size: MaxTheme.Spacing.avatarSize) { _ in }
    }

    @ViewBuilder
    private var connectionStatus: some View {
        switch connection {
        case .connected:
            HStack(spacing: 6) {
                MaxIcon.zap.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 12, height: 12)
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .frame(width: 20, height: 20)
                    .background(MaxTheme.ColorToken.statusGreen.color, in: Circle())
                MaxTheme.text("Connected", style: .body, color: .textPrimary)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Connected")
        case .unpaired:
            HStack(spacing: 6) {
                MaxIcon.plug.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 12, height: 12)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                MaxTheme.text(
                    "Pair this iPhone with Max on your Mac.",
                    style: .caption,
                    color: .textSecondary
                )
                .multilineTextAlignment(.center)
            }
            .accessibilityElement(children: .combine)
        case .offline(_, let reason), .unavailable(let reason, _):
            HStack(spacing: 6) {
                MaxIcon.plug.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 12, height: 12)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                MaxTheme.verbatim(reason, style: .caption, color: .textSecondary)
                    .multilineTextAlignment(.center)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(reason)
        }
    }

    @ViewBuilder
    private var segmentContent: some View {
        switch segment {
        case .activity:
            if let activitySession {
                // The screen loads only until it has loaded once, so ask
                // again each time the segment appears to keep the rows fresh.
                // A row waiting on an approval opens the Approvals segment,
                // the same sheet keyed by segment the root view presents.
                ActivityScreen(
                    session: activitySession,
                    onOpenApproval: { _ in segment = .approvals },
                    onOpenConversation: { id in
                        dismiss()
                        onOpenConversation(id)
                    }
                )
                .task { await activitySession.load() }
            } else {
                IOSUnavailableView(
                    title: connection.unavailableTitle,
                    reason: connection.unavailableReason ?? "",
                    button: unavailableButton
                )
            }
        case .schedules:
            if let schedulesSession {
                SchedulesScreen(embeddedSession: schedulesSession)
            } else {
                IOSUnavailableView(
                    title: connection.unavailableTitle,
                    reason: connection.unavailableReason ?? "",
                    button: unavailableButton
                )
            }
        case .approvals:
            if let approvalsSession, let chatSession {
                ApprovalsSegment(session: approvalsSession, chatSession: chatSession)
            } else {
                IOSUnavailableView(
                    title: connection.unavailableTitle,
                    reason: connection.unavailableReason ?? "",
                    button: unavailableButton
                )
            }
        case .liveView:
            if case .connected(let client, _) = connection {
                LiveViewSegment(client: client)
            } else {
                IOSUnavailableView(
                    title: connection.unavailableTitle,
                    reason: connection.unavailableReason ?? "",
                    button: unavailableButton
                )
            }
        case .soulAndMemory:
            if case .connected(let client, _) = connection {
                SoulAndMemorySegment(client: client)
            } else {
                IOSUnavailableView(
                    title: connection.unavailableTitle,
                    reason: connection.unavailableReason ?? "",
                    button: unavailableButton
                )
            }
        }
    }
}
