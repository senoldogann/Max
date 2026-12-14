import UserNotifications

/// The notification permission, asked the first time a notification is
/// needed, never at launch.
///
/// After the owner's answer the system's setting stands: the apps never ask
/// twice, and a denied permission simply means no banner. Every app-owned
/// notifier asks through this one call, so a Mac with Max running asks once.
@MainActor
enum NotificationPermission {
    static func granted() async -> Bool {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        switch settings.authorizationStatus {
        case .authorized:
            return true
        case .notDetermined:
            let granted = try? await center.requestAuthorization(options: [.alert, .sound])
            return granted == true
        default:
            return false
        }
    }
}
