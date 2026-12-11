import SwiftUI
import MaxKit

/// The profile sheet: close and share circles, the avatar with its edit badge, the name and the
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
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.avatarState = avatarState
        self.connection = connection
        self.chatSession = chatSession
        self.onOpenConversation = onOpenConversation
        _segment = State(initialValue: initialSegment)
        if case .connected(let client) = connection {
            _activitySession = State(initialValue: ActivitySession(client: client, limit: 50))
            _schedulesSession = State(initialValue: SchedulesSession(client: client))
            _approvalsSession = State(initialValue: ApprovalsSession(client: client))
        } else {
            _activitySession = State(initialValue: nil)
            _schedulesSession = State(initialValue: nil)
            _approvalsSession = State(initialValue: nil)
        }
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
    }

    /// The avatar sits in the same row as the close and share
    /// circles, level with them, as in the reference.
    private var topBar: some View {
        HStack {
            CircleIconButton(icon: .close, label: String(localized: "Close the profile"), diameter: 44) {
                dismiss()
            }
            Spacer()
            avatar
            Spacer()
            CircleIconButton(icon: .share, label: String(localized: "Share the profile"), diameter: 44) {
                // Sharing lands with the profile API.
            }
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
            .overlay(alignment: .bottomTrailing) {
                MaxIcon.pencil.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: 32, height: 32)
                    .background(MaxTheme.ColorToken.surface.color, in: Circle())
                    .overlay {
                        Circle().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
                    }
            }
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
        case .offline(_, let reason), .unavailable(let reason):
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
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .schedules:
            if let schedulesSession {
                SchedulesScreen(embeddedSession: schedulesSession)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .approvals:
            if let approvalsSession, let chatSession {
                ApprovalsSegment(session: approvalsSession, chatSession: chatSession)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .liveView:
            if case .connected(let client) = connection {
                LiveViewSegment(client: client)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        case .soulAndMemory:
            if case .connected(let client) = connection {
                SoulAndMemorySegment(client: client)
            } else {
                IOSUnavailableView(reason: connection.unavailableReason ?? "")
            }
        }
    }
}
