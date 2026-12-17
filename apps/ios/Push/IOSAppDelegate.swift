import MaxKit
import UIKit

/// The app delegate SwiftUI cannot replace: it receives the APNs device
/// token and owns the push registrar, so notification handling exists
/// before launch finishes and a tap that cold-launches Max is heard.
final class IOSAppDelegate: NSObject, UIApplicationDelegate {
    let push = PushRegistrar(defaults: .standard)
    let background = IOSBackgroundRefresh()

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        // A shake opens the problem report, even while typing, so it
        // must not also offer undo.
        application.applicationSupportsShakeToEdit = false
        // BGTaskScheduler handlers register before launch finishes.
        background.register()
        background.schedule()
        MetricKitCollector.shared.start()
        return true
    }

    /// A silent wake-up push (task 407); alert pushes are not this handler's.
    func application(
        _ application: UIApplication,
        didReceiveRemoteNotification userInfo: [AnyHashable: Any],
        fetchCompletionHandler completionHandler: @escaping (UIBackgroundFetchResult) -> Void
    ) {
        background.handleRemoteNotification(userInfo: userInfo, completion: completionHandler)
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
