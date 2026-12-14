import AppIntents
import MaxKit

/// Makes the App Intents and App Shortcuts in MaxKit part of the iPhone app.
struct MaxIOSIntents: AppIntentsPackage {
    static var includedPackages: [any AppIntentsPackage.Type] {
        [MaxKitIntentsPackage.self]
    }
}
