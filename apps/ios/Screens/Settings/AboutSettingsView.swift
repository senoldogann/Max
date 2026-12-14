import MaxKit
import SwiftUI

/// Settings: About. The screen itself is shared with the Mac (`AboutScreen`
/// in MaxKit); iOS only adds the settings sheet's pinned header with the back
/// circle, the grouped background and the soft top edge the header needs.
///
/// The engine version needs a connection; the app's own version and build
/// show on an unpaired iPhone too.
struct AboutSettingsView: View {
    let connection: IOSConnection

    var body: some View {
        AboutScreen(
            appVersion: readAppVersion(in: .main),
            surface: .phone,
            client: connection.client
        )
        // A reconnect builds the screen on the new client and loads again.
        .id(connection.token)
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        .scrollEdgeEffectStyle(.soft, for: .top)
        .settingsHeader(
            title: String(localized: "About"),
            buttonIcon: .back,
            buttonLabel: String(localized: "Back"),
            buttonEdge: .leading
        )
    }
}
