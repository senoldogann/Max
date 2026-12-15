import MaxKit
import SwiftUI

extension View {
    /// The floating pill dress of `docs/mac-design.md`: a `surface`
    /// capsule with a hairline and the soft pill shadow.
    func macFloatingPill() -> some View {
        background(MaxTheme.ColorToken.surface.color, in: Capsule())
            .overlay {
                Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .shadow(
                color: .black.opacity(MaxTheme.Shadow.pillOpacity),
                radius: MaxTheme.Shadow.pillRadius, y: MaxTheme.Shadow.pillY
            )
    }
}

/// The "Chats" pill at the chat column's top-left: opens the chat list
/// panel over the chat.
struct MacChatsPill: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                MaxIcon.menu.view(size: 16)
                    .accessibilityHidden(true)
                MaxTheme.text("Chats", style: .namePill)
            }
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .padding(.horizontal, 14)
            .frame(height: 36)
            .macFloatingPill()
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help(Text("Chats"))
        .accessibilityLabel(Text("Chats"))
        .accessibilityIdentifier("mac-chats-pill")
    }
}

/// The inspector's one toggle, floating at the chat column's trailing
/// edge beside the panel it opens, in both of the panel's states
/// (task 534): next to the status pill while the panel is closed, alone
/// while it is open and the status pill stands down. The rail avatar
/// still toggles the panel too, as `docs/mac-design.md` has it, but this
/// pill is the toggle that stays at the trailing edge, so it carries the
/// `inspector-show` / `inspector-hide` identifiers. ⌘I sits on the rail
/// avatar instead, so it works from every destination.
/// No approvals badge: in chat the status pill reads "Approval needed",
/// and the panel's own Approvals segment shows the queue while it is
/// open (decision 3317).
struct MacInspectorTogglePill: View {
    let isInspectorShown: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            MaxIcon.panelRight.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: 36, height: 36)
                .macFloatingPill()
                .contentShape(Circle())
                .accessibilityHidden(true)
        }
        .buttonStyle(.plain)
        .help(isInspectorShown ? Text("Hide panel") : Text("Show panel"))
        .accessibilityLabel(isInspectorShown ? Text("Hide panel") : Text("Show panel"))
        .accessibilityIdentifier(isInspectorShown ? "inspector-hide" : "inspector-show")
    }
}

/// The status pill at the chat column's top-right: the connection state,
/// or the run's status line while one works. It is the one place the
/// state shows in chat (decision 3317): the rail avatar's dot and badge
/// stand down here, and the pill itself stands down while the inspector
/// is open, whose header shows the status then. Clicking it opens the
/// inspector, except on the waiting caption: while the pending card is
/// scrolled out of view the pill reads "Approval needed" (or
/// "Information needed" for a secret request) and a click scrolls the
/// card into view; while the card is on screen the pill reads the
/// normal status, because the card already says what it waits for.
/// Only an approval from another chat opens the inspector's Approvals
/// segment. While disconnected its menu offers Reconnect, which is
/// where the old toolbar's Reconnect lives now; the menu also shares
/// the chat, so the chat carries no toolbar for it.
///
/// It reads the transcript in its own body, so a run moving on redraws
/// only this pill, never the root or the column.
struct MacStatusPill: View {
    let session: ChatSession?
    let connectionState: MacConnectionState
    /// Approvals waiting anywhere, this chat included.
    let pendingApprovals: Int
    let isInspectorShown: Bool
    let onOpenInspector: () -> Void
    /// Opens the inspector on its Approvals segment.
    let onOpenApprovals: () -> Void
    let onReconnect: () -> Void

    var body: some View {
        Menu {
            if connectionState != .connected {
                Button("Reconnect", action: onReconnect)
                Divider()
            }
            if let session {
                ChatShareControl(session: session)
            }
            Button(action: onOpenInspector) { isInspectorShown ? Text("Hide panel") : Text("Show panel") }
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(dotToken.color)
                    .frame(width: 8, height: 8)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(
                    statusText, style: .namePill,
                    color: statusLine?.needsApproval == true ? .link : .textPrimary
                )
                .lineLimit(1)
                .truncationMode(.middle)
            }
            .padding(.horizontal, 14)
            .frame(maxWidth: MaxTheme.Spacing.macStatusPillMaxWidth)
            .frame(height: 36)
            .macFloatingPill()
            .contentShape(Capsule())
        } primaryAction: {
            switch approvalTap {
            case .scrollToCard: session?.scrollToPendingCard()
            case .openApprovals: onOpenApprovals()
            case .none: onOpenInspector()
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .accessibilityLabel(Text(verbatim: statusText))
        .accessibilityIdentifier("mac-status-pill")
    }

    /// What a click does about a waiting card; `.none` while
    /// disconnected, when the pill carries the connection state and a
    /// click opens the inspector as before. A card waiting in this
    /// chat counts only while it is scrolled out of view: on screen,
    /// the card itself is the one place, and the pill reads the
    /// normal status.
    private var approvalTap: ApprovalStatusTap {
        guard connectionState == .connected, let session else { return .none }
        // The notifier counts every chat; this chat's own waiting
        // approvals are the card's business, not the list's. The poll
        // can lag the transcript, so the difference never goes below
        // zero.
        let waitingHere = session.transcript.approvals.filter { $0.status == .pending }.count
        return MaxKit.approvalStatusTap(
            hasPendingInOpenChat: session.transcript.pendingCard != nil
                && !session.pendingCardVisible,
            pendingApprovalsElsewhere: max(0, pendingApprovals - waitingHere)
        )
    }

    /// The run's status line while one works; otherwise the connection
    /// state in words. An approval waiting in another chat still reads
    /// "Approval needed" here: in chat this pill is its one place.
    private var statusLine: ChatStatusLine? {
        guard connectionState == .connected, let session else { return nil }
        if approvalTap == .openApprovals {
            return approvalNeededStatusLine(locale: .current)
        }
        return chatStatusLine(
            for: session.transcript, pendingCardVisible: session.pendingCardVisible,
            locale: .current
        )
    }

    private var statusText: String {
        if let statusLine { return statusLine.text }
        switch connectionState {
        case .connected: return String(localized: "Connected")
        case .reconnecting: return String(localized: "Reconnecting…")
        case .notRunning: return String(localized: "Not running")
        }
    }

    private var dotToken: MaxTheme.ColorToken {
        statusLine?.needsApproval == true ? .badgeYellow : connectionState.dotToken
    }
}
