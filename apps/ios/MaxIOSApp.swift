import MaxKit
import SwiftUI

@main
struct MaxIOSApp: App {
    /// Owns push registration and notification answers; the token callbacks
    /// and a cold-launch notification tap land there.
    @UIApplicationDelegateAdaptor(IOSAppDelegate.self) private var appDelegate
    @AppStorage("appearance") private var appearance: AppearanceChoice = .system

    var body: some Scene {
        WindowGroup {
            IOSRootView(push: appDelegate.push)
                .preferredColorScheme(colorScheme(for: appearance))
        }
    }
}
