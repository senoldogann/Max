import UIKit

/// The app delegate SwiftUI cannot replace: it receives the APNs device
/// token and owns the push registrar, so notification handling exists
/// before launch finishes and a tap that cold-launches Max is heard.
final class IOSAppDelegate: NSObject, UIApplicationDelegate {
    let push = PushRegistrar(defaults: .standard)

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        // A shake opens the problem report, even while typing, so it
        // must not also offer undo.
        application.applicationSupportsShakeToEdit = false
        return true
    }

    func application(
        _ application: UIApplication,
        didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data
    ) {
        push.didRegister(deviceToken: deviceToken)
    }

    func application(
        _ application: UIApplication,
        didFailToRegisterForRemoteNotificationsWithError error: Error
    ) {
        push.didFailToRegister(error: error)
    }
}
