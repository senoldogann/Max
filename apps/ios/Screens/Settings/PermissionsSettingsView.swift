import SwiftUI
import MaxKit

/// Settings → Permissions. The screen itself is shared with the Mac
/// (`PermissionPolicyScreen` in MaxKit): the seven policy rows to read
/// and tighten, then the Mac's grant report. iOS only adds the settings
/// sheet's pinned header (with the soft top edge it needs, since it has no
/// fill of its own) and, without a connection, the same unavailable view as
/// the other screens.
struct PermissionsSettingsView: View {

    let connection: IOSConnection
    /// The way back the root built for this connection; nil while
    /// unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    init(connection: IOSConnection, unavailableButton: IOSUnavailableButton?) {
        self.connection = connection
        self.unavailableButton = unavailableButton
    }

    var body: some View {
        content
            .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
            .scrollEdgeEffectStyle(.soft, for: .top)
            .environment(\.maxStateFill, .groupedSurface)
            .settingsHeader(
                title: String(localized: "Permissions"),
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
            PermissionPolicyScreen(client: client, surface: .phone)
                .id(connection.token)
        }
    }
}
