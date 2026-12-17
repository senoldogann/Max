import Foundation
import MaxKit
import Observation
import UIKit
import UserNotifications
import os

/// Push registration and notification answers for the iOS app.
///
/// Owned by the app delegate, so the categories and the notification
/// delegate exist before launch finishes and a tap that cold-launches Max
/// is heard. Permission is asked once, in context: after a paired
/// connection the root view shows a short explanation row, and only its
/// button raises the system prompt. Every usable connection calls `start`,
/// which sends the hex token to maxd; it goes again whenever iOS hands over
/// a new one. The APPROVAL category's Allow and Deny actions, and the
/// APPROVAL_DENY_ONLY category's Deny action, decide the approval in the
/// background (`PushRegistrar+Responses.swift`); the APPROVAL_OPEN
/// category offers Open and Deny only, for an approval whose card shows
/// the whole stored text the owner approves (task 319 round 2); tapping
/// the body asks the root view to open the matching screen.
@MainActor
@Observable
final class PushRegistrar: NSObject {
    /// The explanation row is up: paired, never asked, not yet decided.
    private(set) var showsExplanation = false
    /// The "pushes are off" row is up: this Mac reports it cannot send
    /// pushes, so asking for permission would promise nothing.
    private(set) var showsPushUnavailable = false
    /// Bumped when a tapped push wants a screen opened. The destination
    /// itself is consumed once, which also covers a cold-launch tap that
    /// arrived before the root view could hear the bump.
    private(set) var navigationCount = 0

    /// The conversation on screen right now, kept current by the root
    /// view: a finished-run push about it refreshes the chat instead
    /// of bannering over it (task 229). Nil when no chat is showing.
    var visibleConversationID: String?
    /// Refreshes the open chat, set by the root view with the session
    /// it runs; called for a push `pushPresentation` answers
    /// `.refreshOpenChat` for.
    var onRefreshOpenChat: (() -> Void)?

    private var pendingDestination: PushDestination?
    /// The live connection's client, set by `start`. Internal, not
    /// private: the response handling in its own file decides through it.
    var client: MaxClient?
    private var isPaired = false
    private var promptGeneration = 0
    private var pushAvailability: PushAvailability = .unverified
    private var notificationAuthorization: UNAuthorizationStatus?
    /// The newest token iOS gave us that maxd has not accepted yet.
    private var pendingHexToken: String?
    /// Notification answers that could not be sent yet, kept across the
    /// process and sent on the next usable connection. Internal, not
    /// private: the response handling in its own file queues into it.
    let decisionQueue: ApprovalDecisionQueue
    /// Sends the answers typed on a finished-run notification (task 461)
    /// and keeps the ones that could not be sent yet, in MaxKit, the same
    /// steps as the Mac's. Internal for the responses file and the root.
    let replies: NotificationReplySender
    /// Guards the queued-decision flush against a second one starting
    /// while the first is awaiting maxd, which would send an answer
    /// twice. Internal for the flush in the responses file.
    var isFlushingQueuedDecisions = false
    /// Live Activity token observation (task 617,
    /// `PushRegistrar+LiveActivity.swift`): the generation tells a
    /// restarted observation's tasks from the ones they replaced, so a
    /// stale task never uploads through a newer connection or removes a
    /// newer task's entry. Internal for that file.
    var liveActivityGeneration = 0
    var liveActivityTasks: [Task<Void, Never>] = []
    var liveActivityTokenTasks: [String: Task<Void, Never>] = [:]
    var liveActivitiesEnabled: Bool?

    private let defaults: UserDefaults
    let logger = Logger(subsystem: "dev.senoldogan.max", category: "Push")

    /// The category maxd puts in `aps.category` for an approval push.
    static let categoryID = "APPROVAL"
    /// The category maxd puts in `aps.category` instead when the approval
    /// covers a category the oldest supported app cannot describe
    /// (docs/architecture/agent/notifications.md): Deny only, so the lock screen never
    /// offers Allow for it. Its Deny is the same action as APPROVAL's.
    static let denyOnlyCategoryID = "APPROVAL_DENY_ONLY"
    /// Open and Deny only, no Allow: for a card whose whole stored text
    /// the owner approves (task 319 round 2) or whose Command row the
    /// push cannot show whole (review-424-r2), a tap opens the full card.
    /// An older build that never registered this category shows such a
    /// push with no action buttons, which is the safe side.
    static let openCategoryID = "APPROVAL_OPEN"
    static let allowActionID = "APPROVAL_ALLOW"
    static let openActionID = "APPROVAL_OPEN_ACTION"
    static let denyActionID = "APPROVAL_DENY"
    /// The category of the local notification saying an Allow or Deny from
    /// a notification did not reach maxd.
    static let failedCategoryID = "APPROVAL_FAILED"
    /// The categories maxd puts in `aps.category` for a finished and a
    /// blocked run. Their placeholder hides the reply and the usage
    /// message on the lock screen; the finished one carries the reply
    /// text input (task 461), the blocked one has no actions.
    static let finishedCategoryID = "RUN_FINISHED"
    static let blockedCategoryID = "RUN_BLOCKED"
    /// The table with the push strings the app writes itself.
    static let table = "PushMessages"
    /// Set once the owner has answered the explanation row either way, so
    /// it never nags. The system's own answer stands after that.
    private static let askedKey = "pushPermissionAsked"

    init(defaults: UserDefaults) {
        self.defaults = defaults
        decisionQueue = ApprovalDecisionQueue(defaults: defaults)
        replies = NotificationReplySender(notices: SystemNotificationReplyNotices())
        super.init()
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.setNotificationCategories(Self.categories())
    }

    /// The approval category with its Allow and Deny actions, the
    /// Deny-only and open-only approval categories, the category of the
    /// failure notice, and the finished-run category with its reply and
    /// the blocked-run one. With previews hidden on the lock screen, each
    /// shows its fixed title and a placeholder instead of the body, which
    /// carries what Max wants to do.
    private static func categories() -> Set<UNNotificationCategory> {
        let allow = UNNotificationAction(
            identifier: allowActionID,
            title: String(localized: "Allow"),
            // Allow opens Max: with an enrolled proof key, maxd asks for
            // Face ID before it allows (docs/device-proof.md section 4),
            // and proof prompts come only from the foreground app.
            options: [.authenticationRequired, .foreground]
        )
        let deny = UNNotificationAction(
            identifier: denyActionID,
            title: String(localized: "Deny"),
            options: [.destructive, .authenticationRequired]
        )
        let approval = UNNotificationCategory(
            identifier: categoryID,
            actions: [allow, deny],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(localized: "An approval request", table: table),
            options: [.hiddenPreviewsShowTitle]
        )
        let denyOnly = UNNotificationCategory(
            identifier: denyOnlyCategoryID,
            actions: [deny],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(localized: "An approval request", table: table),
            options: [.hiddenPreviewsShowTitle]
        )
        let failed = UNNotificationCategory(
            identifier: failedCategoryID,
            actions: [],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(localized: "An answer that didn’t reach your Mac", table: table),
            options: [.hiddenPreviewsShowTitle]
        )
        let open = UNNotificationAction(
            identifier: openActionID,
            title: String(localized: "Open"),
            options: [.foreground]
        )
        let openCategory = UNNotificationCategory(
            identifier: openCategoryID,
            actions: [open, deny],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(localized: "An approval request", table: table),
            options: [.hiddenPreviewsShowTitle]
        )
        let finishedCategory = UNNotificationCategory(
            identifier: finishedCategoryID,
            // The reply needs an unlocked device, as Allow and Deny do.
            actions: [notificationReplyAction()],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(
                localized: "Max finished a task for you"
            ),
            options: []
        )
        let blockedCategory = UNNotificationCategory(
            identifier: blockedCategoryID,
            actions: [],
            intentIdentifiers: [],
            hiddenPreviewsBodyPlaceholder: String(
                localized: "Max can’t start right now"
            ),
            options: []
        )
        return [approval, denyOnly, openCategory, failed, finishedCategory, blockedCategory]
    }

    /// The usable connection to decide approvals and store the token
    /// through, on launch and on every reconnect. Only a paired connection
    /// asks for permission or registers: the Simulator's local connection
    /// can still answer a simulated push.
    /// Permission presentation, unlike token and reply handling, also
    /// needs the current paired session and its accepted version answer.
    func start(
        client: MaxClient, isPaired: Bool, currentAvailability: () -> PushAvailability
    ) async {
        suspendPermissionPrompt()
        let generation = promptGeneration
        self.client = client
        self.isPaired = isPaired
        guard isPaired else {
            stopLiveActivityObservation()
            return
        }
        updatePushAvailability(currentAvailability(), client: client)
        startLiveActivityObservation(client: client)
        // Answers tapped while no connection could take them go out
        // first, before anything else this connection does.
        await flushQueuedDecisions(client: client)
        await drainReplies(client: client)
        await sendPendingToken()
        // The token still goes up when pushes are off: if the Mac gains
        // APNs later, the stored token makes pushes work without asking.
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        guard promptGeneration == generation, self.client === client, self.isPaired else { return }
        notificationAuthorization = settings.authorizationStatus
        updatePushAvailability(currentAvailability(), client: client)
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            UIApplication.shared.registerForRemoteNotifications()
        default:
            break
        }
    }

    /// A version watch can learn that a restarted engine no longer sends pushes
    /// without dropping the connection. Only the current paired client may set it.
    func updatePushAvailability(_ availability: PushAvailability, client: MaxClient) {
        guard self.client === client, isPaired else { return }
        pushAvailability = availability
        showsPushUnavailable = availability == .verified(false)
        refreshExplanation()
    }

    private func refreshExplanation() {
        showsExplanation = notificationAuthorization == .notDetermined
            && pushAvailability.permitsPrompt && !defaults.bool(forKey: Self.askedKey)
    }

    /// Retire only the permission UI and its settings read, not queued work.
    func suspendPermissionPrompt() {
        promptGeneration += 1
        pushAvailability = .unverified
        notificationAuthorization = nil
        showsExplanation = false
        showsPushUnavailable = false
    }

    /// Pairing finished: answers an earlier pairing queued must not go
    /// out through the new one, so both queues start empty.
    func clearQueuedDecisions() {
        decisionQueue.clear()
        NotificationReplyStore.removeAll()
    }

    /// This iPhone unpaired itself: no more registration, no decisions
    /// through the revoked token, and no queued answer goes out through
    /// a later pairing.
    func stop() {
        stopLiveActivityObservation()
        client = nil
        isPaired = false
        suspendPermissionPrompt()
        decisionQueue.clear()
        NotificationReplyStore.removeAll()
        pendingHexToken = nil
        UIApplication.shared.unregisterForRemoteNotifications()
    }

    /// Max came to the front: send the queued replies through the live
    /// connection without waiting for a reconnect, which an app whose
    /// connection never dropped would not get (task 461). The sender's
    /// guard keeps this from overlapping the drain in `start`.
    func drainQueuedReplies() {
        guard let client, isPaired else { return }
        Task { await drainReplies(client: client) }
    }

    /// The explanation row's button: raise the system prompt, once.
    func requestPermission(client: MaxClient, availability: PushAvailability) async {
        guard self.client === client, isPaired, showsExplanation, availability.permitsPrompt else { return }
        let generation = promptGeneration
        defaults.set(true, forKey: Self.askedKey)
        showsExplanation = false
        do {
            let granted = try await UNUserNotificationCenter.current()
                .requestAuthorization(options: [.alert, .sound])
            if granted, promptGeneration == generation, self.client === client, isPaired {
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

    /// The "pushes are off" row's close button: hidden until the next
    /// start, which shows it again while the Mac still reports no pushes.
    func dismissPushUnavailable() {
        showsPushUnavailable = false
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

    /// The destination a tapped push asked for, still waiting to be
    /// consumed: the hooks peek so a tap that must wait for the first
    /// connect stays queued instead of being taken and dropped.
    var waitingDestination: PushDestination? { pendingDestination }

    /// The destination a tapped push asked for, once.
    func consumeDestination() -> PushDestination? {
        defer { pendingDestination = nil }
        return pendingDestination
    }

    /// A tap on the notification body: ask the root view for its screen.
    func open(_ destination: PushDestination) {
        pendingDestination = destination
        navigationCount += 1
    }

    /// Sends the pending token when a paired connection can take it. The
    /// environment is read from this build's embedded provisioning
    /// profile; a build whose profile cannot be read registers nothing,
    /// and a failure keeps the token pending for the next start instead
    /// of dropping it.
    private func sendPendingToken() async {
        guard let client, isPaired, let hex = pendingHexToken else { return }
        do {
            let environment = try pushEnvironment(
                provisioningProfile: provisioningProfileData()
            )
            try await client.registerPushToken(
                hexToken: hex,
                environment: environment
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

    /// The bytes of this build's `embedded.mobileprovision`, or nil when
    /// the build has none (App Store and TestFlight builds, whose tokens
    /// belong to production). A profile that exists but cannot be read
    /// throws instead of reading as none.
    func provisioningProfileData() throws -> Data? {
        guard let url = Bundle.main.url(
            forResource: "embedded", withExtension: "mobileprovision"
        ) else { return nil }
        do {
            return try Data(contentsOf: url)
        } catch {
            throw PushProvisioningError.unreadableProfile
        }
    }
}
