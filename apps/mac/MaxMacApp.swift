import SwiftUI

@main
struct MaxMacApp: App {
    var body: some Scene {
        WindowGroup {
            MacRootView()
        }
        .defaultSize(width: 1100, height: 720)

        Settings {
            MacPermissionsView()
        }
    }
}
