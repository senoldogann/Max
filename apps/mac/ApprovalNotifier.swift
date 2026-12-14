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
    private(set) var reconnectRequestCount = 0
    private(set) var pendingReconnectRequest = false
    /// Bumped when a finished run's notification is clicked, so the
    /// root view can open its home chat scrolled to that run (task
    /// 567); the pending request covers a click with no root view up.
    /// Set in `ApprovalNotifier+RunOpen.swift`, like `failedNoticeIDs`.
    var runOpenRequestCount = 0
    var pendingRunOpenRequest: (conversationID: String, runID: String?)?
    /// Bumped after a decision made from a notification succeeded, so an
    /// open panel reloads without waiting for its next poll. A refused
    /// decision does not bump it: nothing was decided.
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
    /// way once the approval is no longer pending.
    var failedNoticeIDs: Set<String> = []
    /// Decisions clicked while maxd's token could not be read, as when a
    /// notification outlives the app and its Allow relaunches Max before
    /// maxd is up; sent once a poll connects.
    private var queuedDecisions: [(id: String, allow: Bool)] = []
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
    nonisolated static let failureCategoryID = "approval-decision-failed"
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
        // The failure notice has no actions: tapping it is the action.
        let failureCategory = UNNotificationCategory(
            identifier: Self.failureCategoryID,
            actions: [],
            intentIdentifiers: [],
            options: []
        )
        center.setNotificationCategories([category, failureCategory])
    }

    /// True once per notification click that no root view has handled yet.
    func consumeOpenRequest() -> Bool {
        defer { pendingOpenRequest = false }
        return pendingOpenRequest
    }

    /// True once per 426-notice tap that no root view has handled yet.
    func consumeReconnectRequest() -> Bool {
        defer { pendingReconnectRequest = false }
        return pendingReconnectRequest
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

    /// Sends the decisions clicked while there was no client, oldest first.
    /// Their ids are marked seen first, so the poll that flushed them does
    /// not post a fresh notification for an approval just decided.
    private func flushQueuedDecisions() async {
        guard !isFlushingQueuedDecisions, !queuedDecisions.isEmpty,
            let client = connectedClient()
        else { return }
        isFlushingQueuedDecisions = true
        defer { isFlushingQueuedDecisions = false }
        let queued = queuedDecisions
        queuedDecisions = []
        seenIDs.formUnion(queued.map(\.id))
        for decision in queued {
            await send(decision, with: client)
        }
    }

    /// Sends a decision made from a notification's Allow or Deny action, or
    /// queues it until a poll connects when maxd's token cannot be read yet.
    private func decide(id: String, allow: Bool) async {
        guard let client = connectedClient() else {
            queuedDecisions.append((id: id, allow: allow))
            return
        }
        await send((id: id, allow: allow), with: client)
    }

    /// An allow on this Mac, whose proof key is enrolled at launch, asks
    /// for Touch ID when maxd answers 403 `needs_device_proof`; a deny
    /// never does. A failed or cancelled proof leaves the approval
    /// pending and opens the Approvals panel. The Mac is the local
    /// device, so maxd never answers it `needs_device_key`.
    /// A decision that could not reach maxd at all (it is down or still
    /// starting, as when a notification's Allow relaunched Max) is queued
    /// again and sent after the next successful poll. A 409 for an
    /// approval decided elsewhere is final and silent. Any other
    /// refusal posts the failure notice `approvalDecisionFailureNotice`
    /// sorts out, so the owner is told instead of the answer reaching
    /// only a log line. `decisionCount` counts successes only.
    private func send(_ decision: (id: String, allow: Bool), with client: MaxClient) async {
        notifiedIDs.remove(decision.id)
        saveRememberedIDs()
        let flow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        do {
            _ = try await flow.deciding(
                approvalID: decision.id,
                allow: decision.allow,
                reason: approvalDecisionReason(),
                send: { [client] proof in
                    try await client.decideApproval(
                        id: decision.id, allow: decision.allow, proof: proof
                    )
                }
            )
        } catch {
            switch approvalDecisionFailureOutcome(for: error) {
            case .queueForReconnect:
                logger.warning(
                    "approval decision queued, maxd unreachable: \(error.localizedDescription, privacy: .public)"
                )
                queuedDecisions.append(decision)
            case .openApprovalsPanel:
                // The approval stays pending: Touch ID was cancelled or
                // the key is unusable. Open the panel so the owner can
                // decide there.
                logger.warning(
                    "approval allow needs a device proof that failed: \(error.localizedDescription, privacy: .public)"
                )
                openApprovals()
            case .alreadyDecided:
                logger.warning(
                    "approval decision already decided: \(error.localizedDescription, privacy: .public)"
                )
            case .postNotice(let notice):
                logger.warning(
                    "approval decision failed: \(error.localizedDescription, privacy: .public)"
                )
                await postFailureNotice(decision, notice: notice)
            }
            return
        }
        decisionCount += 1
        // A decision that went through takes its failure notice down
        // with it, without waiting for the next poll.
        if failedNoticeIDs.remove(decision.id) != nil {
            saveRememberedIDs()
            UNUserNotificationCenter.current().removeDeliveredNotifications(
                withIdentifiers: ["approval-decision-failed-\(decision.id)"]
            )
        }
    }

    /// A tap on the 426 failure notice: focus the main window and ask
    /// the root view to re-run its connect and version check. The check
    /// decides what shows; the update screen is never forced.
    private func requestReconnect() {
        pendingReconnectRequest = true
        reconnectRequestCount += 1
        NSApp.activate()
        AppWindows.main?.makeKeyAndOrderFront(nil)
    }

    /// A click on the notification itself: focus the main window and ask the
    /// root view to open the Approvals panel.
    private func openApprovals() {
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
        if content.categoryIdentifier == Self.failureCategoryID {
            // A refused decision's notice: the 426 one re-runs the
            // connect and version check, the other opens Approvals.
            let tap = content.userInfo[Self.failureTapKey] as? String
            Task { @MainActor in
                if tap == Self.failureTapUpdate {
                    self.requestReconnect()
                } else {
                    self.openApprovals()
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
        guard content.categoryIdentifier == Self.categoryID else {
            // Another notifier's banner, such as a device asking to pair:
            // bring Max forward, where the app shows its own news.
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
