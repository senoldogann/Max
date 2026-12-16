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
    /// The launch connection and its sessions, read once when the app
    /// starts: the body re-runs on every appearance change, and reading the
    /// Keychain or building sessions there would repeat that work each time.
    @State private var launch = IOSLaunch.connect()

    var body: some Scene {
        WindowGroup {
            IOSAppRoot(launch: launch, push: appDelegate.push)
                .appearanceSettings(appearance)
                .tint(Color(pair: appearance.tokens.accent))
                // Every switch gets the soft sage track: the ink tint would put the
                // white knob on a near-white track in dark mode.
                .toggleStyle(.maxSwitch)
                // The window carries the choice, not `preferredColorScheme`:
                // an open sheet keeps the scheme it was presented with, and
                // only a window-level override follows every change and hands
                // the window back to the system on "System" (task 217).
                .background {
                    WindowAppearance(choice: appearance.settings.mode)
                        .allowsHitTesting(false)
                }
        }
    }
}
