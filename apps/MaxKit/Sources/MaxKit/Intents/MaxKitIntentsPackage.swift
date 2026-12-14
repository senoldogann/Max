import AppIntents

/// Tells the system that MaxKit holds App Intents.
///
/// The intents live in this package, which each app links statically, so the
/// app build only finds them when the app names the package: each app target
/// has an `AppIntentsPackage` of its own that lists this one in
/// `includedPackages`.
public struct MaxKitIntentsPackage: AppIntentsPackage {}
