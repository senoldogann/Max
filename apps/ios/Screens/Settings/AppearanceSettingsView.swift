import SwiftUI
import MaxKit

/// Settings: Appearance. The screen itself is shared with the Mac
/// (`AppearanceSettingsScreen` in MaxKit); iOS only adds the settings
/// sheet's pinned header with the back circle, and the soft top edge the
/// header needs now that it has no fill of its own.
struct AppearanceSettingsView: View {
    var body: some View {
        AppearanceSettingsScreen()
            .scrollEdgeEffectStyle(.soft, for: .top)
            .settingsHeader(
                title: String(localized: "Appearance"),
                buttonIcon: .back,
                buttonLabel: String(localized: "Back"),
                buttonEdge: .leading
            )
    }
}
