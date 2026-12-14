import AppKit
import Foundation
import MaxKit
import Observation
import UserNotifications
import os

/// Posts a local notification when an approval starts waiting while the main
/// window is not key, so a scheduled run waiting on the owner is noticed with
/// no chat open, and answers it from the banner.
///
/// Owned by the app; `MaxStatusPoller` hands it each poll's pending list, so
/// the app keeps one polling loop for the bar, the Dock badge and the banners.
/// It keeps its own client for the decisions a banner sends, which can arrive
/// long after a poll. Each approval notifies at most once: its id is
/// remembered before the notification is posted, and the remembered ids
/// survive a relaunch in UserDefaults, so a pending approval never notifies
/// twice. Permission is asked the first time an approval arrives, never at
/// launch.
@MainActor
@Observable
final class ApprovalNotifier: NSObject {
    /// Bumped when a notification is clicked, so the root view can open the
    /// Approvals panel. `pendingOpenRequest` covers a click that arrived
    /// while no root view was on screen to hear the bump.
    private(set) var openRequestCount = 0
    private(set) var pendingOpenRequest = false
    /// Bumped when the 426 failure notice is tapped, so the root view
    /// re-runs its connect and version check. It never forces the update
    /// screen: what the check finds decides. `pendingReconnectRequest`
    /// covers a tap that arrived while no root view was on screen.
    /// Set in `ApprovalNotifier+FailureNotice.swift`, like `failedNoticeIDs`.
    var reconnectRequestCount = 0
    var pendingReconnectRequest = false
    /// The approval a notification click named, so the panel opens on
    /// its row; nil for a plain open.
    private var pendingOpenApprovalID: String?
    /// Bumped when a finished run's notification is clicked, so the
    /// root view can open its home chat scrolled to that run (task
    /// 567); the pending request covers a click with no root view up.
    /// Set in `ApprovalNotifier+RunOpen.swift`, like `failedNoticeIDs`.
    var runOpenRequestCount = 0
    var pendingRunOpenRequest: (conversationID: String, runID: String?)?
    /// Bumped after a decision made from a notification was sent, so an
    /// open panel reloads without waiting for its next poll.
    private(set) var decisionCount = 0
    /// How many approvals the last poll listed: the badge on the main
    /// window's inspector toggle. A lost engine leaves the last count, which
    /// the Approvals panel replaces with its own error.
    private(set) var pendingCount = 0

    private var client: MaxClient?
    /// Ids of approvals already seen, so they never notify again; kept in
    /// UserDefaults, so a relaunch does not re-post every pending approval.
    private var seenIDs: Set<String> = []
    /// Ids with a delivered notification still up, so it can be taken down
    /// once the approval is decided somewhere else.
    private var notifiedIDs: Set<String> = []
    /// Ids with a delivered failure notice still up, taken down the same
    /// way once the approval is no longer pending. Internal, because the
    /// notice itself is posted from `ApprovalNotifier+FailureNotice.swift`.
    var failedNoticeIDs: Set<String> = []
    /// Decisions clicked while maxd could not be reached or refused
    /// with a 426, as when a notification outlives the app and its Allow
    /// relaunches Max before maxd is up. The same persistent queue and
    /// rules as the iPhone's (tasks 505 and 509): kept in UserDefaults,
    /// sent once a poll connects, expired and capped the same way.
    private let decisionQueue = ApprovalDecisionQueue(defaults: .standard)
    /// Guards the queued-decision flush against a second one starting while
    /// the first is awaiting maxd, which would send a decision twice.
    private var isFlushingQueuedDecisions = false
    let logger = Logger(subsystem: "dev.senoldogan.max", category: "ApprovalNotifier")
    /// The remembered ids, as UserDefaults keys. The sets are saved
    /// together after every poll and every notification decision.
    /// Internal, not private, because the failure notice lives in
    /// `ApprovalNotifier+FailureNotice.swift`.
    private static let seenIDsKey = "approvalNotifier.seenIDs"
    private static let notifiedIDsKey = "approvalNotifier.notifiedIDs"
    private static let failedNoticeIDsKey = "approvalNotifier.failedNoticeIDs"

    private nonisolated static let categoryID = "approval-waiting"
    /// The category with no actions, for a card with a Command row:
    /// a tap opens the full card instead of offering Allow for a
    /// command the banner cannot show whole (review-424-r2).
    private nonisolated static let openCategoryID = "approval-waiting-open"
    nonisolated static let failedCategoryID = "approval-decision-failed"
    private static let allowActionID = "approval-allow"
    private static let denyActionID = "approval-deny"
    nonisolated static let approvalIDKey = "approval_id"
    /// What tapping a failure notice does: `update` re-runs the connect
    /// and version check, `approvals` opens the Approvals panel.
    nonisolated static let failureTapKey = "failure_tap"
    nonisolated static let failureTapUpdate = "update"
    nonisolated static let failureTapApprovals = "approvals"

    override init() {
        super.init()
        let defaults = UserDefaults.standard
        seenIDs = Set(defaults.stringArray(forKey: Self.seenIDsKey) ?? [])
        notifiedIDs = Set(defaults.stringArray(forKey: Self.notifiedIDsKey) ?? [])
        failedNoticeIDs = Set(defaults.stringArray(forKey: Self.failedNoticeIDsKey) ?? [])
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        // Allow brings Max forward: with an enrolled proof key, maxd asks
        // for Touch ID before it allows (docs/device-proof.md section 4),
        // and proof prompts come only from the foreground app.
        let allow = UNNotificationAction(
            identifier: Self.allowActionID, title: String(localized: "Allow"),
            options: [.foreground]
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
        let openCategory = UNNotificationCategory(
            identifier: Self.openCategoryID,
            actions: [],
            intentIdentifiers: [],
            options: []
        )
        // The failure notice has no actions: tapping it is the action.
        let failed = UNNotificationCategory(
            identifier: Self.failedCategoryID,
            actions: [],
            intentIdentifiers: [],
            options: []
        )
        center.setNotificationCategories([category, openCategory, failed])
    }

    /// True once per notification click that no root view has handled yet.
    func consumeOpenRequest() -> Bool {
        defer { pendingOpenRequest = false }
        return pendingOpenRequest
    }

    /// The approval the last notification click named, once.
    func consumeOpenApprovalID() -> String? {
        defer { pendingOpenApprovalID = nil }
        return pendingOpenApprovalID
    }

    /// One poll's pending list: notify about approvals never seen before, take
    /// down banners whose approval is no longer pending, and send the decisions
    /// that were queued while maxd could not be reached, with the token maxd
    /// accepts now.
    func applyPolled(_ pending: [Approval]) async {
        pendingCount = pending.count
        // Saved on every exit below, so a relaunch never re-posts an
        // approval this poll already remembered.
        defer { saveRememberedIDs() }
        await flushQueuedDecisions()
        takeDownDecidedNotifications(pending: pending)
        let fresh = newPendingApprovals(seenIDs: seenIDs, pending: pending)
        seenIDs.formUnion(fresh.map(\.id))
        // The remembered ids only cover what is still pending: a decided
        // approval never comes back, so its id leaves the stored set.
        seenIDs = seenIDs.intersection(pending.map(\.id))
        guard !fresh.isEmpty, !AppWindows.mainIsKey else { return }
        guard await NotificationPermission.granted() else { return }
        for approval in fresh {
            await post(approval)
        }
    }

    /// The remembered ids, as UserDefaults arrays, so a relaunch keeps
    /// them. An approval that was decided meanwhile leaves `seenIDs` on
    /// the next poll, which prunes it to the pending list.
    func saveRememberedIDs() {
        let defaults = UserDefaults.standard
        defaults.set(Array(seenIDs), forKey: Self.seenIDsKey)
        defaults.set(Array(notifiedIDs), forKey: Self.notifiedIDsKey)
        defaults.set(Array(failedNoticeIDs), forKey: Self.failedNoticeIDsKey)
    }

    private func takeDownDecidedNotifications(pending: [Approval]) {
        let stillPending = Set(pending.map(\.id))
        let decided = notifiedIDs.subtracting(stillPending)
        if !decided.isEmpty {
            notifiedIDs.subtract(decided)
            UNUserNotificationCenter.current().removeDeliveredNotifications(
                withIdentifiers: decided.map { "approval-\($0)" }
            )
        }
        // A failure notice comes down with its approval: once the
        // request is no longer pending there is nothing left to answer.
        let failedDecided = failedNoticeIDs.subtracting(stillPending)
        if !failedDecided.isEmpty {
            failedNoticeIDs.subtract(failedDecided)
            UNUserNotificationCenter.current().removeDeliveredNotifications(
                withIdentifiers: failedDecided.map { "approval-decision-failed-\($0)" }
            )
        }
    }

    private func post(_ approval: Approval) async {
        let content = UNMutableNotificationContent()
        content.title = String(localized: "Max is waiting for you")
        // The localized question, never the engine's English debug summary.
        content.body = approvalListTitle(for: approval, locale: .current)
        content.sound = .default
        content.categoryIdentifier =
            approvalNotificationKind(details: approval.details) == .openOnly
            ? Self.openCategoryID : Self.categoryID
        content.userInfo = [
            Self.approvalIDKey: approval.id,
            "summary": approvalListTitle(for: approval, locale: .current),
        ]
        let request = UNNotificationRequest(
            identifier: "approval-\(approval.id)", content: content, trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
            notifiedIDs.insert(approval.id)
        } catch {
            // The id stays seen, so a failed post never retries as a second
            // notification for the same approval.
            logger.warning(
                "approval notification failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    /// The client, made from maxd's current token file when there is none.
    private func connectedClient() -> MaxClient? {
        if let client { return client }
        do {
            let connected = try MacConnection.localClient()
            client = connected
            return connected
        } catch {
            logger.warning(
                "approvals could not read maxd's token: \(error.localizedDescription, privacy: .public)"
            )
            return nil
        }
    }

    /// Sends the queued decisions oldest first once a poll connects.
    /// Their ids are marked seen first, so the poll that flushed them
    /// does not post a fresh notification for an approval just decided.
    /// Expired entries drop unsent and lose their failure notices.
    private func flushQueuedDecisions() async {
        guard !isFlushingQueuedDecisions, let client = connectedClient() else { return }
        isFlushingQueuedDecisions = true
        defer { isFlushingQueuedDecisions = false }
        seenIDs.formUnion(decisionQueue.pending().map(\.approvalID))
        let expiredIDs = await decisionQueue.flush { decision in
            await send(decision, with: client, fromQueue: true)
        }
        for expiredID in expiredIDs {
            removeFailureNotice(approvalID: expiredID)
        }
    }

    /// Sends a decision made from a notification's Allow or Deny action,
    /// or queues it until a poll connects when maxd's token cannot be
    /// read yet, with the failure notice posted so the owner knows the
    /// answer has not landed.
    private func decide(id: String, allow: Bool, summary: String?) async {
        let decision = QueuedApprovalDecision(approvalID: id, allow: allow, summary: summary)
        guard let client = connectedClient() else {
            enqueue(decision)
            await postFailure(.couldNotSend, approvalID: id)
            return
        }
        let outcome = await send(decision, with: client)
        if outcome == .retryLater {
            enqueue(decision)
        }
    }

    /// Queues one answer; entries the cap pushes out lose their failure
    /// notices, since their answers will never be sent.
    private func enqueue(_ decision: QueuedApprovalDecision) {
        for droppedID in decisionQueue.enqueue(decision) {
            removeFailureNotice(approvalID: droppedID)
        }
    }

    /// An allow on this Mac, whose proof key is enrolled at launch, asks
    /// for Touch ID when maxd answers 403 `needs_device_proof`, naming
    /// what it approves; a deny never does. A failed or cancelled proof
    /// leaves the approval pending, drops any queued entry, posts the
    /// failure notice and opens the Approvals panel. The Mac is the
    /// local device, so maxd never answers it `needs_device_key`.
    /// Only a decision that could not reach maxd or was refused with a
    /// 426 queues, as on the iPhone; any other refusal drops the entry
    /// and posts the failure notice, except a 409, which is final and
    /// silent. `approvalDecisionFailureOutcome` sorts the failure into
    /// queue, panel, already decided or notice. Returns the queue
    /// outcome for the caller.
    private func send(
        _ decision: QueuedApprovalDecision, with client: MaxClient, fromQueue: Bool = false
    ) async -> ApprovalDecisionSendOutcome {
        notifiedIDs.remove(decision.approvalID)
        saveRememberedIDs()
        let flow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        do {
            _ = try await flow.deciding(
                approvalID: decision.approvalID,
                allow: decision.allow,
                reason: approvalDecisionReason(summary: decision.summary),
                send: { [client] proof in
                    try await client.decideApproval(
                        id: decision.approvalID, allow: decision.allow, proof: proof
                    )
                }
            )
            removeFailureNotice(approvalID: decision.approvalID)
            decisionCount += 1
            return .delivered
        } catch let failure as DeviceProofFailure {
            logger.warning(
                "approval allow needs a device proof that failed: \(String(describing: failure), privacy: .public)"
            )
            await postFailure(.couldNotSend, approvalID: decision.approvalID)
            openApprovals(approvalID: decision.approvalID)
            decisionCount += 1
            return .refused
        } catch {
            logger.warning(
                "approval decision failed: \(error.localizedDescription, privacy: .public)"
            )
            let outcome = approvalDecisionSendOutcome(for: error)
            switch approvalDecisionFailureOutcome(for: error) {
            case .queueForReconnect:
                // A queued entry's notice was posted when it queued; a
                // flush that still cannot reach maxd does not repost it
                // on every poll.
                if !fromQueue {
                    await postFailure(.couldNotSend, approvalID: decision.approvalID)
                }
            case .openApprovalsPanel:
                await postFailure(.couldNotSend, approvalID: decision.approvalID)
                openApprovals(approvalID: decision.approvalID)
            case .alreadyDecided:
                // A 409 is final and silent; a stale notice comes down.
                removeFailureNotice(approvalID: decision.approvalID)
            case .postNotice(let notice):
                if !(fromQueue && outcome == .retryLater) {
                    await postFailure(notice, approvalID: decision.approvalID)
                }
            }
            decisionCount += 1
            return outcome
        }
    }

    /// A click on the notification itself: focus the main window and ask the
    /// root view to open the Approvals panel.
    private func openApprovals(approvalID: String?) {
        pendingOpenApprovalID = approvalID
        pendingOpenRequest = true
        openRequestCount += 1
        NSApp.activate()
        AppWindows.main?.makeKeyAndOrderFront(nil)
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
        if content.categoryIdentifier == Self.failedCategoryID {
            // A refused decision's notice: the 426 one re-runs the
            // connect and version check, the other opens Approvals.
            let tap = content.userInfo[Self.failureTapKey] as? String
            let approvalID = content.userInfo[Self.approvalIDKey] as? String
            Task { @MainActor in
                if tap == Self.failureTapUpdate {
                    self.requestReconnect()
                } else {
                    self.openApprovals(approvalID: approvalID)
                }
            }
            completionHandler()
            return
        }
        if content.categoryIdentifier == RunNotifier.categoryID {
            openRunFromNotification(content.userInfo)
            completionHandler()
            return
        }
        guard content.categoryIdentifier == Self.categoryID
            || content.categoryIdentifier == Self.openCategoryID
        else {
            // Another notifier's banner, such as a device asking to pair:
            // bring Max forward, where the app shows its own news.
            Task { @MainActor in NSApp.activate() }
            completionHandler()
            return
        }
        let approvalID = content.userInfo[Self.approvalIDKey] as? String
        let summary = content.userInfo["summary"] as? String
        Task { @MainActor in
            switch actionID {
            case Self.allowActionID:
                if let approvalID {
                    await self.decide(id: approvalID, allow: true, summary: summary)
                }
            case Self.denyActionID:
                if let approvalID {
                    await self.decide(id: approvalID, allow: false, summary: summary)
                }
            default:
                self.openApprovals(approvalID: approvalID)
            }
        }
        completionHandler()
    }
}
