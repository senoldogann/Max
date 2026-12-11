import MaxKit
import SwiftUI

@main
struct MaxIOSApp: App {
    /// Owns push registration and notification answers; the token callbacks
    /// and a cold-launch notification tap land there.
    @UIApplicationDelegateAdaptor(IOSAppDelegate.self) private var appDelegate
    /// The device's appearance settings, injected at the root so every
    /// screen reads the same tokens and recolors together.
    @State private var appearance = AppearanceSettingsStore()

    var body: some Scene {
        WindowGroup {
            IOSAppRoot(
                connection: IOSConnection.connect(),
                push: appDelegate.push
            )
                .appearanceSettings(appearance)
                .tint(Color(pair: appearance.tokens.accent))
                .preferredColorScheme(colorScheme(for: appearance.settings.mode))
        }
    }
}
