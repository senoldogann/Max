import MaxKit
import SwiftUI

@main
struct MaxIOSApp: App {
    @AppStorage("appearance") private var appearance: AppearanceChoice = .system

    var body: some Scene {
        WindowGroup {
            IOSAppRoot(connection: IOSConnection.connect())
                .preferredColorScheme(colorScheme(for: appearance))
        }
    }
}
