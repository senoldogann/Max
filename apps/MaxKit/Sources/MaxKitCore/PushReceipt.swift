import Foundation

/// Task 838: the receipt shared by the engine's `push_sent` log and the app's
/// `push_opened` log. The payload carries the id the engine sent as `apns-id`.
public enum PushReceipt {
    /// The custom payload key carrying the APNs notification id.
    public static let idKey = "push_id"

    /// The app's log line for an opened alert push, or nil for local and
    /// malformed notifications. Only the id is logged, never the payload.
    public static func openedLogLine(userInfo: [String: Any]) -> String? {
        guard let raw = userInfo[idKey] as? String, let id = UUID(uuidString: raw) else {
            return nil
        }
        return "push_opened apns_id=\(id.uuidString.lowercased())"
    }
}
