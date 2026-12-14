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

/// The status pill at the chat column's top-right: the connection state,
/// or the run's status line while one works. It is the one place the
/// state shows in chat (decision 3317): the rail avatar's dot and badge
/// stand down here, and the pill itself stands down while the inspector
/// is open, whose header shows the status then. Clicking it opens the
/// inspector, except on "Approval needed": a card waiting in this chat
/// scrolls into view, and only an approval from another chat opens the
/// inspector's Approvals segment. While disconnected its menu offers
/// Reconnect, which is where the old toolbar's Reconnect lives now.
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
            }
            .padding(.horizontal, 14)
            .frame(height: 36)
            .macFloatingPill()
            .contentShape(Capsule())
        } primaryAction: {
            switch approvalTap {
            case .scrollToCard: session?.requestScrollToPendingApproval()
            case .openApprovals: onOpenApprovals()
            case .none: onOpenInspector()
            }
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel(Text(verbatim: statusText))
        .accessibilityIdentifier("mac-status-pill")
    }

    /// What a click does about a waiting approval; `.none` while
    /// disconnected, when the pill carries the connection state and a
    /// click opens the inspector as before.
    private var approvalTap: ApprovalStatusTap {
        guard connectionState == .connected else { return .none }
        return MaxKit.approvalStatusTap(
            hasPendingInOpenChat: session?.transcript.hasPendingApproval == true,
            pendingApprovals: pendingApprovals
        )
    }

    /// The run's status line while one works; otherwise the connection
    /// state in words. An approval waiting in another chat still reads
    /// "Approval needed" here: in chat this pill is its one place.
    private var statusLine: ChatStatusLine? {
        guard connectionState == .connected, let session else { return nil }
        if approvalTap != .none {
            return approvalNeededStatusLine(locale: .current)
        }
        return chatStatusLine(for: session.transcript, locale: .current)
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
