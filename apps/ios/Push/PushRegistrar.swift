import Foundation
import MaxKit
import Observation
import UIKit
import UserNotifications
import os

/// Where tapping a push takes the owner.
enum PushDestination {
    /// The profile sheet on its Approvals segment.
    case approvals
    /// The Feed tab.
    case feed
    /// The profile sheet on its Activity segment.
    case activity
    /// The profile sheet on its Schedules segment.
    case schedules
    /// The update-needed screen for the side that must update, from a
    /// tapped notice that a 426 refused the owner's answer.
    case updateNeeded(UpdateSide)
}

/// Push registration and notification answers for the iOS app.
///
/// Owned by the app delegate, so the category and the notification delegate
/// exist before launch finishes and a tap that cold-launches Max is heard.
/// Permission is asked once, in context: after a paired connection the root
/// view shows a short explanation row, and only its button raises the
/// system prompt. Registration then sends the hex token to maxd, and again
/// whenever iOS hands over a new one. The APPROVAL category's Allow and
/// Deny actions decide the approval in the background; tapping the body
/// asks the root view to open the matching screen.
@MainActor
@Observable
final class PushRegistrar: NSObject {
    /// The explanation row is up: paired, never asked, not yet decided.
    private(set) var showsExplanation = false
    /// Bumped when a tapped push wants a screen opened. The destination
    /// itself is consumed once, which also covers a cold-launch tap that
    /// arrived before the root view could hear the bump.
    private(set) var navigationCount = 0

    private var pendingDestination: PushDestination?
    private var client: MaxClient?
    private var isPaired = false
    /// The newest token iOS gave us that maxd has not accepted yet.
    private var pendingHexToken: String?
    /// Decisions tapped before the first connection, as when a push
    /// outlives the app and its Allow relaunches Max; sent on `start`.
    private var queuedDecisions: [(id: String, allow: Bool)] = []

    private let defaults: UserDefaults
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "Push")

    /// The category maxd puts in `aps.category` for an approval push.
    private static let categoryID = "APPROVAL"
    private static let allowActionID = "APPROVAL_ALLOW"
    private static let denyActionID = "APPROVAL_DENY"
    /// The categories maxd puts in `aps.category` for a finished and a
    /// blocked run. Neither has actions: their placeholder hides the
    /// reply and the usage message on the lock screen.
    private static let finishedCategoryID = "RUN_FINISHED"
    private static let blockedCategoryID = "RUN_BLOCKED"
    /// Set once the owner has answered the explanation row either way, so
    /// it never nags. The system's own answer stands after that.
    private static let askedKey = "pushPermissionAsked"

    init(defaults: UserDefaults) {
        self.defaults = defaults
        super.init()
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        let allow = UNNotificationAction(
            identifier: Self.allowActionID,
            title: String(localized: "Allow"),
            // Allow opens Max: with an enrolled proof key, maxd asks for
            // Face ID before it allows (docs/device-proof.md section 4),
            // and proof prompts come only from the foreground app.
            options: [.authenticationRequired, .foreground]
        )
        let deny = UNNotificationAction(
            identifier: Self.denyActionID,
            title: String(localized: "Deny"),
            options: [.destructive, .authenticationRequired]
        )
        let category = UNNotificationCategory(
            identifier: Self.categoryID,
            actions: [allow, deny],
            intentIdentifiers: [],
            options: []
        )
        let finishedCategory = UNNotificationCategory(
            identifier: Self.finishedCategoryID,
            actions: [],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(
                localized: "Max finished a task for you"
            ),
            options: []
        )
        let blockedCategory = UNNotificationCategory(
            identifier: Self.blockedCategoryID,
            actions: [],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(
                localized: "Max can’t start right now"
            ),
            options: []
        )
        center.setNotificationCategories([category, finishedCategory, blockedCategory])
    }

    /// The connection to decide approvals and store the token through.
    /// Only a paired connection asks for permission or registers: the
    /// Simulator's local connection can still answer a simulated push.
    func start(client: MaxClient, isPaired: Bool) async {
        self.client = client
        self.isPaired = isPaired
        if !queuedDecisions.isEmpty {
            let queued = queuedDecisions
            queuedDecisions = []
            for decision in queued {
                await decide(id: decision.id, allow: decision.allow)
            }
        }
        guard isPaired else {
            showsExplanation = false
            return
        }
        await sendPendingToken()
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            UIApplication.shared.registerForRemoteNotifications()
        case .notDetermined:
            showsExplanation = !defaults.bool(forKey: Self.askedKey)
        default:
            showsExplanation = false
        }
    }

    /// This iPhone unpaired itself: no more registration, no decisions
    /// through the revoked token.
    func stop() {
        client = nil
        isPaired = false
        showsExplanation = false
        pendingHexToken = nil
        queuedDecisions = []
        UIApplication.shared.unregisterForRemoteNotifications()
    }

    /// The explanation row's button: raise the system prompt, once.
    func requestPermission() async {
        defaults.set(true, forKey: Self.askedKey)
        showsExplanation = false
        do {
            let granted = try await UNUserNotificationCenter.current()
                .requestAuthorization(options: [.alert, .sound])
            if granted {
                UIApplication.shared.registerForRemoteNotifications()
            }
        } catch {
            logger.warning(
                "notification permission request failed: \(error.localizedDescription)"
            )
        }
    }

    /// The explanation row's close button: never ask again.
    func dismissExplanation() {
        defaults.set(true, forKey: Self.askedKey)
        showsExplanation = false
    }

    /// iOS handed over a device token, new or unchanged. It goes to maxd
    /// now, or on the next `start` when no paired connection is up yet.
    func didRegister(deviceToken: Data) {
        let hex = hexPushToken(deviceToken)
        guard !hex.isEmpty else { return }
        pendingHexToken = hex
        Task { await sendPendingToken() }
    }

    /// Registration failed, as in the Simulator without a signed build or
    /// with no network. Nothing retries here: the next paired start
    /// registers again.
    func didFailToRegister(error: Error) {
        logger.warning(
            "push registration failed: \(error.localizedDescription)"
        )
    }

    /// The destination a tapped push asked for, once.
    func consumeDestination() -> PushDestination? {
        defer { pendingDestination = nil }
        return pendingDestination
    }

    private var isDebugBuild: Bool {
        #if DEBUG
            true
        #else
            false
        #endif
    }

    /// Sends the pending token when a paired connection can take it. A
    /// failure keeps it pending for the next start instead of dropping it.
    private func sendPendingToken() async {
        guard let client, isPaired, let hex = pendingHexToken else { return }
        do {
            try await client.registerPushToken(
                hexToken: hex,
                environment: pushEnvironment(isDebugBuild: isDebugBuild)
            )
            if pendingHexToken == hex {
                pendingHexToken = nil
            }
        } catch {
            logger.warning(
                "storing the push token failed: \(error.localizedDescription)"
            )
        }
    }

    /// Sends a decision made from a notification's Allow or Deny action.
    /// A 409 (already decided, run ended) is final and silent: the run is
    /// not waiting on this answer. Any other failure posts the local
    /// notice `approvalDecisionFailureNotice(for:)` decides — a 426 names
    /// the side to update, the rest say the answer could not be sent —
    /// never only a log line, and never a blind retry against a possibly
    /// decided approval (task 390). An allow from a device with a proof
    /// key asks for Face ID when maxd answers 403 `needs_device_proof`; a
    /// deny never does. A failed or cancelled proof, or a 403
    /// `needs_device_key` (this phone has no key while another device has
    /// one), leaves the approval pending and opens Approvals, where
    /// allowing again shows the hint.
    private func decide(id: String, allow: Bool) async {
        guard let client else {
            queuedDecisions.append((id: id, allow: allow))
            return
        }
        let flow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        do {
            _ = try await flow.deciding(
                approvalID: id,
                allow: allow,
                reason: approvalDecisionReason(),
                send: { [client] proof in
                    try await client.decideApproval(id: id, allow: allow, proof: proof)
                }
            )
        } catch let failure as DeviceProofFailure {
            // The approval stays pending: Face ID was cancelled or the key
            // is unusable. Open Approvals so the owner can decide there.
            logger.warning(
                "allowing approval \(id) from a push needs a proof that failed: \(String(describing: failure))"
            )
            open(.approvals)
        } catch {
            logger.warning(
                "deciding approval \(id) from a push failed: \(error.localizedDescription)"
            )
            if let notice = approvalDecisionFailureNotice(for: error) {
                await post(notice, approvalID: id)
            }
        }
    }

    /// Posts one failed answer's local notice. The identifier is stable
    /// per approval, so a repeated failure replaces the notice instead
    /// of stacking. A posting failure can only be logged: there is no
    /// second channel left to tell the owner through.
    private func post(
        _ notice: ApprovalDecisionFailureNotice, approvalID: String
    ) async {
        let content = UNMutableNotificationContent()
        content.title = notice.title(locale: .current)
        content.body = notice.body(locale: .current)
        content.sound = .default
        content.userInfo = notice.userInfo(approvalID: approvalID)
        let request = UNNotificationRequest(
            identifier: notice.requestIdentifier(approvalID: approvalID),
            content: content,
            trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
        } catch {
            logger.warning(
                "posting the failed-answer notice for approval \(approvalID) failed: \(error.localizedDescription)"
            )
        }
    }

    /// A tap on the notification body: ask the root view for its screen.
    private func open(_ destination: PushDestination) {
        pendingDestination = destination
        navigationCount += 1
    }
}

extension PushRegistrar: UNUserNotificationCenterDelegate {
    /// A push that arrives in the foreground still banners: an approval
    /// waiting on the owner is worth interrupting for.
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
        let userInfo = response.notification.request.content.userInfo
        var payload: [String: Any] = [:]
        for (key, value) in userInfo {
            if let key = key as? String {
                payload[key] = value
            }
        }
        let kind = pushKind(userInfo: payload)
        Task { @MainActor in
            switch actionID {
            case Self.allowActionID:
                if case .approval(let id, _) = kind {
                    await self.decide(id: id, allow: true)
                }
            case Self.denyActionID:
                if case .approval(let id, _) = kind {
                    await self.decide(id: id, allow: false)
                }
            case UNNotificationDefaultActionIdentifier:
                switch kind {
                case .approval:
                    self.open(.approvals)
                case .runFinished:
                    self.open(.feed)
                case .runBlocked, .runFailed:
                    self.open(.activity)
                case .scheduleDisabled:
                    self.open(.schedules)
                case .approvalDecisionFailed:
                    self.open(.approvals)
                case .approvalDecisionUpdateNeeded(_, let side):
                    self.open(.updateNeeded(side))
                case nil:
                    break
                }
            default:
                break
            }
        }
        completionHandler()
    }
}
