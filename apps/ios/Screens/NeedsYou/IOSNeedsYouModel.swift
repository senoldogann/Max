import Foundation
import MaxKit
import Observation
import UserNotifications

/// What the iPhone's Needs you row, list sheet and icon badge show. A 404 or a
/// missing capability means an older engine: no count, and the sheet says so.
@MainActor
@Observable
final class IOSNeedsYouModel {
    private(set) var list: NeedsYouList?
    private(set) var isLoading = false
    private(set) var isUnavailable = false
    private(set) var failure: String?

    /// The count the row and the icon badge show: zero while the engine is older.
    var count: Int { isUnavailable ? 0 : list?.count ?? 0 }

    var items: [NeedsYouItem] { list?.items ?? [] }

    /// What the sheet shows; a failed refresh marks the cached list stale
    /// instead of letting an empty one read as all clear (task 919).
    var sheetState: NeedsYouSheetState {
        .resolve(
            isLoading: isLoading, isUnavailable: isUnavailable, list: list, failure: failure
        )
    }

    func load(client: MaxClient) async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let engine = try await client.serverInfo()
            list = try await client.needsYou(engine: engine)
            isUnavailable = false
            failure = nil
        } catch {
            if isMissingCapability(error) {
                list = nil
                isUnavailable = true
                failure = nil
            } else {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    private func isMissingCapability(_ error: Error) -> Bool {
        if error is EngineCapabilityMissing { return true }
        if case MaxClientError.http(let statusCode, _) = error { return statusCode == 404 }
        return false
    }
}

/// The iPhone's icon badge: the engine's needs-you count (task 334).
@MainActor
enum IOSAppBadge {
    static func setCount(_ count: Int) async {
        let badge = max(0, count)
        await withCheckedContinuation { continuation in
            UNUserNotificationCenter.current().setBadgeCount(badge) { _ in
                continuation.resume()
            }
        }
    }
}
