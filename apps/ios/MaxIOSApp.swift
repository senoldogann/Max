import MaxKit
import SwiftUI

@main
struct MaxIOSApp: App {
    /// The device's appearance settings, injected at the root so every
    /// screen reads the same tokens and recolors together.
    @State private var appearance = AppearanceSettingsStore()

    var body: some Scene {
        WindowGroup {
            IOSAppRoot(connection: IOSConnection.connect())
                .appearanceSettings(appearance)
                .tint(Color(pair: appearance.tokens.accent))
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
    }
}
