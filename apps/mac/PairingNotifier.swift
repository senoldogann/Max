import AppKit
import Foundation
import MaxKit
import Observation
import UserNotifications
import os

/// Polls maxd for devices waiting to pair and asks the owner, app-wide,
/// whether each one may use Max.
///
/// Owned by the app and started when the app starts, so polling runs for
/// the life of the app, not of one window: a phone can ask to pair while
/// only Settings or the menu bar is open. It connects on its own and
/// reconnects when polls keep failing, because maxd may have restarted and
/// written a new local token.
///
/// The question is a floating panel, not a modal alert: polling, approval
/// notifications and the rest of the app keep running while it is open.
/// The panel comes to the front only when what it shows changes, and never
/// takes keyboard focus on its own, so typing elsewhere cannot answer it.
/// When Max is not the active app, a notification says a device is asking.
/// The state machine is MaxKit's pure `applyPendingPairings` and
/// `settlePairingPrompt`.
@MainActor
@Observable
final class PairingNotifier {
    /// The device on screen, the queue behind it and every id taken in.
    private(set) var prompt: PairingPromptState = .empty
    /// What the owner should know about requests that ended without their
    /// answer, or answers that did not reach maxd, oldest first.
    private(set) var notices: [PairingNotice] = []
    /// The device whose answer is on its way to maxd; the buttons wait.
    private(set) var decidingID: Int?

    private var client: MaxClient?
    private var pollTask: Task<Void, Never>?
    private var failedPolls = 0
    private var panel: PairingPromptPanel?
    private var shownContent: PairingPanelContent?
    /// Devices with a banner still in Notification Center, taken down once
    /// they are no longer waiting.
    private var bannerIDs: Set<Int> = []
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "PairingNotifier")

    /// Starts polling, once. Later calls are no-ops.
    func start() {
        guard pollTask == nil else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await pollOnce()
                try? await Task.sleep(for: .seconds(5))
            }
        }
    }

    /// Sends the owner's answer for the device on screen. Success or a 404
    /// (maxd no longer waits for it) settles that device only, so a poll
    /// that moved on while the answer was in flight keeps its place. Any
    /// other failure keeps the question with the reason, because the
    /// device is still pending and can be answered again.
    func decide(allow: Bool) async {
        guard let device = prompt.asking, let client, decidingID == nil else { return }
        decidingID = device.id
        defer { decidingID = nil }
        do {
            try await client.decidePairing(id: device.id, allow: allow)
            notices.removeAll { $0.deviceIDs.contains(device.id) }
            prompt = settlePairingPrompt(prompt, id: device.id)
        } catch where isPairingNoLongerPending(error) {
            notices.append(lapsedNotice([device]))
            prompt = settlePairingPrompt(prompt, id: device.id)
        } catch {
            logger.warning("pairing decision failed: \(error.localizedDescription, privacy: .public)")
            notices.append(
                PairingNotice(
                    deviceIDs: [device.id],
                    text: String(
                        format: String(localized: "Your answer for “%@” did not reach Max: %@"),
                        device.name, error.localizedDescription
                    )
                )
            )
        }
        refreshPanel()
    }

    /// Clears every notice; the panel closes when nothing else is on it.
    func dismissNotices() {
        notices = []
        refreshPanel()
    }

    /// One poll: connect if needed, then fold maxd's pending list into the
    /// prompt. A device whose answer is in flight is not reported as
    /// lapsed here; the answer's own result says what happened. After three
    /// failed polls in a row the next one reconnects first.
    private func pollOnce() async {
        if client == nil {
            guard case .ready(_, _, _, let connected) = await MacConnection.connect() else {
                logger.warning("pairing poll could not connect to maxd")
                return
            }
            client = connected
        }
        guard let client else { return }
        do {
            let pending = try await client.pendingPairings()
            failedPolls = 0
            let update = applyPendingPairings(prompt, pending: pending)
            prompt = update.state
            let lapsed = update.lapsed.filter { $0.id != decidingID }
            if !lapsed.isEmpty {
                notices.append(lapsedNotice(lapsed))
            }
            refreshPanel()
        } catch {
            logger.warning("pairing poll failed: \(error.localizedDescription, privacy: .public)")
            failedPolls += 1
            if failedPolls >= 3 {
                self.client = nil
                failedPolls = 0
            }
        }
    }

    /// Closes the panel when it has nothing to show. Otherwise brings it to
    /// the front, without making it key, only when its content changed, and
    /// says so with a notification when Max is not the active app.
    private func refreshPanel() {
        withdrawSettledBanners()
        guard prompt.asking != nil || !notices.isEmpty else {
            panel?.close()
            panel = nil
            shownContent = nil
            return
        }
        let content = PairingPanelContent(askingID: prompt.asking?.id, noticeIDs: notices.map(\.id))
        guard content != shownContent else { return }
        let isNewQuestion = content.askingID != nil && content.askingID != shownContent?.askingID
        shownContent = content
        let panel = self.panel ?? PairingPromptPanel(notifier: self)
        self.panel = panel
        panel.present()
        if isNewQuestion, let device = prompt.asking, !NSApp.isActive {
            Task { await notifyAsking(device) }
        }
    }

    /// Takes down banners for devices that are no longer waiting, answered
    /// here or ended in maxd.
    private func withdrawSettledBanners() {
        let waiting = Set(([prompt.asking].compactMap { $0 } + prompt.queue).map(\.id))
        let settled = bannerIDs.subtracting(waiting)
        guard !settled.isEmpty else { return }
        bannerIDs.subtract(settled)
        UNUserNotificationCenter.current()
            .removeDeliveredNotifications(withIdentifiers: settled.map(pairingBannerID))
    }

    /// A banner for a device asking while Max is in the background. Clicking
    /// it brings Max forward, where the panel already waits.
    private func notifyAsking(_ device: PendingDevice) async {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        if settings.authorizationStatus == .notDetermined {
            _ = try? await center.requestAuthorization(options: [.alert, .sound])
        }
        let content = UNMutableNotificationContent()
        content.title = String(format: String(localized: "Pair “%@”?"), device.name)
        content.body = String(localized: "Answer in Max on this Mac.")
        content.sound = .default
        content.categoryIdentifier = PairingNotice.notificationCategory
        let request = UNNotificationRequest(
            identifier: pairingBannerID(device.id), content: content, trigger: nil
        )
        do {
            try await center.add(request)
            bannerIDs.insert(device.id)
            withdrawSettledBanners()
        } catch {
            logger.warning("pairing notification failed: \(error.localizedDescription, privacy: .public)")
        }
    }
}

/// One line the panel shows under the question, with the devices it is
/// about so a later successful answer can take it back.
struct PairingNotice: Identifiable, Equatable {
    /// The notification category for pairing banners, so the approvals
    /// delegate leaves them alone.
    static let notificationCategory = "pairing-asking"

    let id = UUID()
    let deviceIDs: Set<Int>
    let text: String
}

/// What the panel shows, to tell a real change from a repeated poll.
private struct PairingPanelContent: Equatable {
    let askingID: Int?
    let noticeIDs: [UUID]
}

/// The owner's notice for devices whose request ended unanswered. Names are
/// format arguments, never catalog keys.
private func lapsedNotice(_ devices: [PendingDevice]) -> PairingNotice {
    let names = devices.map { "“\($0.name)”" }.formatted(.list(type: .and))
    return PairingNotice(
        deviceIDs: Set(devices.map(\.id)),
        text: String(
            format: String(
                localized: "The pairing request from %@ ended before it was answered. Pair again from Settings."
            ),
            names
        )
    )
}

/// The notification id of the banner for one pending device.
private func pairingBannerID(_ deviceID: Int) -> String {
    "pairing-\(deviceID)"
}
