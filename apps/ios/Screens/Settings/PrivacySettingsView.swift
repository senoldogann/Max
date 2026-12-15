import SwiftUI
import MaxKit

/// Settings → Privacy. The screen itself is shared with the Mac
/// (`PrivacyScreen` in MaxKit); iOS only adds the settings sheet's pinned
/// header and, without a connection, the same unavailable view as the other
/// pages. An erase here unpairs this iPhone, so it leaves through
/// `onErased` the way Devices does.
struct PrivacySettingsView: View {

    let connection: IOSConnection
    /// Called after this iPhone erases Max on the Mac; its token is revoked.
    let onErased: () -> Void
    /// The way back the root built for this connection; nil while
    /// unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    init(
        connection: IOSConnection,
        onErased: @escaping () -> Void,
        unavailableButton: IOSUnavailableButton?
    ) {
        self.connection = connection
        self.onErased = onErased
        self.unavailableButton = unavailableButton
    }

    var body: some View {
        content
            .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
            .scrollEdgeEffectStyle(.soft, for: .top)
            .environment(\.maxStateFill, .groupedSurface)
            .settingsHeader(
                title: String(localized: "Privacy"),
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
            PrivacyScreen(client: client, surface: .phone, onErased: onErased)
                .id(connection.token)
        }
    }
}
