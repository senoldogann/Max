import SwiftUI
import MaxKit

/// Settings → Approvals: the past decisions with the connector or app
/// icon and the site or app each one touched. The list itself is shared
/// with the Mac (`ApprovalHistoryScreen` in MaxKit); iOS only adds the
/// settings sheet's pinned header and, without a connection, the same
/// unavailable view as the other screens.
struct ApprovalsSettingsView: View {

    let connection: IOSConnection
    /// The way back the root built for this connection; nil while
    /// unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    var body: some View {
        content
            .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
            .scrollEdgeEffectStyle(.soft, for: .top)
            .environment(\.maxStateFill, .groupedSurface)
            .settingsHeader(
                title: String(localized: "Approvals"),
                buttonIcon: .back,
                buttonLabel: String(localized: "Back"),
                buttonEdge: .leading
            )
    }

    @ViewBuilder
    private var content: some View {
        switch connection {
        case .offline(_, let reason), .unavailable(let reason, _):
            IOSUnavailableView(
                title: connection.unavailableTitle, reason: reason, button: unavailableButton
            )
        case .unpaired:
            IOSUnavailableView(
                title: nil,
                reason: String(localized: "Pair this iPhone with Max on your Mac."),
                button: nil
            )
        case .connected(let client, _):
            // Keyed by the token, so a reconnect tapped on this page
            // builds the screen on the new client and loads again.
            ApprovalHistoryScreen(client: client)
                .id(connection.token)
        }
    }
}
