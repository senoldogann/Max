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
/// or the run's status line while one works. Clicking it opens the
/// inspector; while disconnected its menu offers Reconnect, which is
/// where the old toolbar's Reconnect lives now.
///
/// It reads the transcript in its own body, so a run moving on redraws
/// only this pill, never the root or the column.
struct MacStatusPill: View {
    let session: ChatSession?
    let connectionState: MacConnectionState
    let isInspectorShown: Bool
    let onOpenInspector: () -> Void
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
            onOpenInspector()
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel(Text(verbatim: statusText))
        .accessibilityIdentifier("mac-status-pill")
    }

    /// The run's status line while one works; otherwise the connection
    /// state in words.
    private var statusLine: ChatStatusLine? {
        guard connectionState == .connected, let session else { return nil }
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
