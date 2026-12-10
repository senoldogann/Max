import AppKit
import Foundation
import MaxKit
import Observation
import UserNotifications

/// Polls maxd for pending approvals and posts a local notification when a
/// new one appears while the main window is not key, so a scheduled run
/// waiting on the owner is noticed with no chat open.
///
/// Owned by the app, so polling runs for the life of the app, not of one
/// window. Each approval notifies at most once: its id is remembered before
/// the notification is posted, and a reconnect keeps the remembered ids.
/// Permission is asked the first time an approval arrives, never at launch.
@MainActor
@Observable
final class ApprovalNotifier: NSObject {
    /// Bumped when a notification is clicked, so the root view can open the
    /// Approvals panel. `pendingOpenRequest` covers a click that arrived
    /// while no root view was on screen to hear the bump.
    private(set) var openRequestCount = 0
    private(set) var pendingOpenRequest = false
    /// Bumped after a decision made from a notification, so an open panel
    /// reloads without waiting for its next poll.
    private(set) var decisionCount = 0

    private var client: MaxClient?
    private var pollTask: Task<Void, Never>?
    private var seenIDs: Set<String> = []
    /// Ids with a delivered notification still up, so it can be taken down
    /// once the approval is decided somewhere else.
    private var notifiedIDs: Set<String> = []
    /// Decisions clicked before the first connection, as when a notification
    /// outlives the app and its Allow relaunches Max; sent on `start`.
    private var queuedDecisions: [(id: String, allow: Bool)] = []

    private nonisolated static let categoryID = "approval-waiting"
    private static let allowActionID = "approval-allow"
    private static let denyActionID = "approval-deny"
    private nonisolated static let approvalIDKey = "approval_id"

    override init() {
        super.init()
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        let allow = UNNotificationAction(
            identifier: Self.allowActionID, title: String(localized: "Allow"), options: []
        )
        let deny = UNNotificationAction(
            identifier: Self.denyActionID, title: String(localized: "Deny"), options: [.destructive]
        )
        let category = UNNotificationCategory(
            identifier: Self.categoryID,
            actions: [allow, deny],
            intentIdentifiers: [],
            options: []
        )
        center.setNotificationCategories([category])
    }

    /// Starts polling with this client, or swaps the client after a
    /// reconnect. The remembered ids survive the swap.
    func start(client: MaxClient) {
        self.client = client
        if !queuedDecisions.isEmpty {
            let queued = queuedDecisions
            queuedDecisions = []
            Task {
                for decision in queued {
                    await decide(id: decision.id, allow: decision.allow)
                }
            }
        }
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await pollOnce()
                try? await Task.sleep(for: .seconds(5))
            }
        }
    }

    /// True once per notification click that no root view has handled yet.
    func consumeOpenRequest() -> Bool {
        defer { pendingOpenRequest = false }
        return pendingOpenRequest
    }

    /// One poll: notify about approvals never seen before, and take down
    /// notifications whose approval is no longer pending. A failed poll
    /// changes nothing; the next one retries.
    private func pollOnce() async {
        guard let client else { return }
        let pending: [Approval]
        do {
            pending = try await client.listApprovals(status: .pending, limit: 30)
        } catch {
            return
        }
        takeDownDecidedNotifications(pending: pending)
        let fresh = newPendingApprovals(seenIDs: seenIDs, pending: pending)
        seenIDs.formUnion(fresh.map(\.id))
        guard !fresh.isEmpty, !isMainWindowKey else { return }
        guard await permissionGranted() else { return }
        for approval in fresh {
            await post(approval)
        }
    }

    private func takeDownDecidedNotifications(pending: [Approval]) {
        let stillPending = Set(pending.map(\.id))
        let decided = notifiedIDs.subtracting(stillPending)
        guard !decided.isEmpty else { return }
        notifiedIDs.subtract(decided)
        UNUserNotificationCenter.current().removeDeliveredNotifications(
            withIdentifiers: decided.map { "approval-\($0)" }
        )
    }

    /// Asks for permission when it has never been asked, which is the first
    /// approval's arrival; after that the system's answer stands.
    private func permissionGranted() async -> Bool {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        switch settings.authorizationStatus {
        case .authorized:
            return true
        case .notDetermined:
            let granted = try? await center.requestAuthorization(
                options: [.alert, .sound]
            )
            return granted == true
        default:
            return false
        }
    }

    private func post(_ approval: Approval) async {
        let content = UNMutableNotificationContent()
        content.title = String(localized: "Max is waiting for you")
        content.body = approval.summary
        content.sound = .default
        content.categoryIdentifier = Self.categoryID
        content.userInfo = [Self.approvalIDKey: approval.id]
        let request = UNNotificationRequest(
            identifier: "approval-\(approval.id)", content: content, trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
            notifiedIDs.insert(approval.id)
        } catch {
            // The id stays seen, so a failed post never retries as a second
            // notification for the same approval.
        }
    }

    /// Sends a decision made from a notification's Allow or Deny action.
    private func decide(id: String, allow: Bool) async {
        guard let client else {
            queuedDecisions.append((id: id, allow: allow))
            return
        }
        notifiedIDs.remove(id)
        _ = try? await client.decideApproval(id: id, allow: allow)
        decisionCount += 1
    }

    /// A click on the notification itself: focus the main window and ask the
    /// root view to open the Approvals panel.
    private func openApprovals() {
        pendingOpenRequest = true
        openRequestCount += 1
        NSApp.activate()
        mainWindow?.makeKeyAndOrderFront(nil)
    }

    private var mainWindow: NSWindow? {
        NSApp.windows.first { $0.identifier?.rawValue.contains("main") == true }
            ?? NSApp.windows.first { $0.canBecomeMain && $0.isVisible }
            ?? NSApp.windows.first { $0.canBecomeMain }
    }

    private var isMainWindowKey: Bool {
        if let mainWindow {
            return mainWindow.isKeyWindow
        }
        return NSApp.keyWindow != nil
    }
}

extension ApprovalNotifier: UNUserNotificationCenterDelegate {
    /// The app is running but its main window is not key (that is why the
    /// notification was posted), so the banner still shows.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let actionID = response.actionIdentifier
        let content = response.notification.request.content
        guard content.categoryIdentifier == Self.categoryID else {
            // Another notifier's banner, such as a device asking to pair:
            // bring Max forward, where that notifier's own UI waits.
            Task { @MainActor in NSApp.activate() }
            completionHandler()
            return
        }
        let approvalID = content.userInfo[Self.approvalIDKey] as? String
        Task { @MainActor in
            switch actionID {
            case Self.allowActionID:
                if let approvalID { await self.decide(id: approvalID, allow: true) }
            case Self.denyActionID:
                if let approvalID { await self.decide(id: approvalID, allow: false) }
            default:
                self.openApprovals()
            }
        }
        completionHandler()
    }
}
