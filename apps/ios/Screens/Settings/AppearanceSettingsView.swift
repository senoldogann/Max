import SwiftUI
import MaxKit

/// Settings: Appearance. The screen itself is shared with the Mac
/// (`AppearanceSettingsScreen` in MaxKit); iOS only adds the settings
/// sheet's pinned header with the back circle.
struct AppearanceSettingsView: View {
    var body: some View {
        AppearanceSettingsScreen()
            .settingsHeader(
                title: String(localized: "Appearance"),
                buttonIcon: .back,
                buttonLabel: String(localized: "Back"),
                buttonEdge: .leading
            )
    }
}
