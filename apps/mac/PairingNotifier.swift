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
    /// The device on screen, queued requests, and unexpired seen requests.
    private(set) var prompt: PairingPromptState = .empty
    /// What the owner should know about requests that ended without their
    /// answer, or answers that may not have reached maxd, oldest first.
    private(set) var notices: [PairingNotice] = []
    /// The device whose answer is on its way to maxd; the buttons wait.
    private(set) var deciding: PairingRequestIdentity?
    private(set) var identityEpoch = UUID()

    private var client: MaxClient?
    private var promptClient: MaxClient?
    private var pollTask: Task<Void, Never>?
    private var failedPolls = 0
    private var nextRead = 0
    private var appliedRead = 0
    private var panel: PairingPromptPanel?
    private var shownContent: PairingPanelContent?
    /// Devices with a banner still in Notification Center, taken down once
    /// they are no longer waiting.
    private var banners: [PairingRequestIdentity: String] = [:]
    /// Devices whose answer failed in a way that may still have reached
    /// maxd, such as a timeout.
    private var unconfirmed: Set<PairingRequestIdentity> = []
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

    /// Recheck that the displayed request still belongs to the same local
    /// identity before answering. A replacement needs its own owner click.
    func decide(device: PendingDevice, epoch: UUID, allow: Bool) async {
        let request = device.requestIdentity
        guard deciding == nil, epoch == identityEpoch, let boundClient = promptClient else { return }
        guard let current = pairingAnswerTarget(prompt, request: request) else {
            if !prompt.queue.contains(where: { $0.requestIdentity == request }) {
                reportGone([device])
                refreshPanel()
            }
            return
        }
        guard current == device else { return }
        deciding = request
        defer { if epoch == identityEpoch { deciding = nil } }
        let client: MaxClient
        do {
            guard let current = try await validateAnswer(device, epoch: epoch, client: boundClient)
            else { return }
            client = current
        } catch {
            reportUnsentAnswer(device, epoch: epoch, error: error, possiblySent: false)
            return
        }
        do {
            try await client.decidePairing(id: device.id, allow: allow)
            guard epoch == identityEpoch else { return }
            notices.removeAll { $0.requests.contains(request) }
            unconfirmed.remove(request)
            prompt = settlePairingPrompt(prompt, request: request)
        } catch where isPairingNoLongerPending(error) {
            guard epoch == identityEpoch else { return }
            replaceNotices(for: [request], with: lapsedNotice([device]))
            unconfirmed.remove(request)
            prompt = settlePairingPrompt(prompt, request: request)
        } catch {
            reportUnsentAnswer(device, epoch: epoch, error: error, possiblySent: true)
            return
        }
        refreshPanel()
    }

    private func validateAnswer(
        _ device: PendingDevice, epoch: UUID, client: MaxClient
    ) async throws -> MaxClient? {
        guard let refreshed = connectedClient(refresh: true) else {
            throw URLError(.cannotConnectToHost)
        }
        guard refreshed.usesSameDevice(as: client), epoch == identityEpoch else { return nil }
        nextRead += 1
        let read = nextRead
        let pending = try await client.pendingPairings()
        let fresh = read >= appliedRead
        let sameIdentity = epoch == identityEpoch
        let outcome = pairingAnswerAfterRead(
            displayed: device, current: pairingAnswerTarget(prompt, request: device.requestIdentity),
            pending: pending, fresh: fresh, sameIdentity: sameIdentity, now: .now
        )
        guard sameIdentity else { return nil }
        if fresh {
            appliedRead = read
            applyPoll(pending)
        }
        switch outcome {
        case .drop:
            return nil
        case .lapsed:
            reportGone([device])
            prompt = settlePairingPrompt(prompt, request: device.requestIdentity)
            refreshPanel()
            return nil
        case .send:
            break
        }
        guard let current = connectedClient(refresh: true) else {
            throw URLError(.cannotConnectToHost)
        }
        return current.usesSameDevice(as: client) && epoch == identityEpoch ? client : nil
    }

    private func reportUnsentAnswer(
        _ device: PendingDevice, epoch: UUID, error: Error, possiblySent: Bool
    ) {
        guard epoch == identityEpoch else { return }
        let request = device.requestIdentity
        replaceNotices(for: [request], with: unsentNotice(device, reason: ownerFacingErrorText(for: error)))
        if possiblySent { unconfirmed.insert(request) }
        refreshPanel()
    }

    /// Clears every notice; the panel closes when nothing else is on it.
    func dismissNotices() {
        notices = []
        refreshPanel()
    }

    /// One poll: fold maxd's pending list into the prompt. A device whose
    /// answer is in flight is not reported here; the answer's own result
    /// says what happened. A device whose answer may not have arrived gets
    /// "check Settings" rather than "it lapsed", because maxd may have
    /// applied that answer. After three failed polls in a row the next one
    /// rereads maxd's token.
    private func pollOnce() async {
        guard let client = connectedClient() else { return }
        let epoch = identityEpoch
        nextRead += 1
        let read = nextRead
        do {
            let pending = try await client.pendingPairings()
            guard epoch == identityEpoch, read >= appliedRead else { return }
            appliedRead = read
            failedPolls = 0
            applyPoll(pending)
        } catch {
            guard epoch == identityEpoch, read >= appliedRead else { return }
            logger.warning("pairing poll failed: \(error.localizedDescription, privacy: .public)")
            failedPolls += 1
            if failedPolls >= 3 {
                self.client = nil
                failedPolls = 0
            }
        }
    }

    private func applyPoll(_ pending: [PendingDevice]) {
        let update = applyPendingPairings(prompt, pending: pending)
        prompt = update.state
        reportGone(update.lapsed.filter { $0.requestIdentity != deciding })
        refreshPanel()
    }

    /// Keep a prompt on transient failures, but never carry it across a
    /// confirmed change of the local device token.
    private func connectedClient(refresh: Bool = false) -> MaxClient? {
        if !refresh, let client { return client }
        do {
            let candidate = try MacConnection.localClient()
            if let bound = promptClient, candidate.usesSameDevice(as: bound) {
                client = bound
                return bound
            }
            promptClient = candidate
            client = candidate
            resetPrompt()
            return candidate
        } catch {
            logger.warning("pairing could not read maxd's token: \(error.localizedDescription, privacy: .public)")
            return nil
        }
    }

    private func resetPrompt() {
        identityEpoch = UUID()
        prompt = .empty
        deciding = nil
        unconfirmed = []
        failedPolls = 0
        refreshPanel()
    }

    /// Notices for devices maxd stopped waiting for without this Mac's answer
    /// being confirmed.
    private func reportGone(_ gone: [PendingDevice]) {
        guard !gone.isEmpty else { return }
        let uncertain = gone.filter { unconfirmed.contains($0.requestIdentity) }
        let lapsed = gone.filter { !unconfirmed.contains($0.requestIdentity) }
        unconfirmed.subtract(gone.map(\.requestIdentity))
        for device in uncertain {
            replaceNotices(for: [device.requestIdentity], with: uncertainNotice(device))
        }
        let alreadyReported = Set(notices.filter { $0.kind != .unsent }.flatMap(\.requests))
        let newLapses = lapsed.filter { !alreadyReported.contains($0.requestIdentity) }
        if !newLapses.isEmpty {
            replaceNotices(for: Set(newLapses.map(\.requestIdentity)), with: lapsedNotice(newLapses))
        }
    }

    /// Drops earlier notices about these devices and adds `notice`.
    private func replaceNotices(for ids: Set<PairingRequestIdentity>, with notice: PairingNotice) {
        notices.removeAll { !$0.requests.isDisjoint(with: ids) }
        notices.append(notice)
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
        let content = PairingPanelContent(askingRequest: prompt.asking?.requestIdentity, noticeIDs: notices.map(\.id))
        // Shown again while hidden too: hiding Max hides the panel, and a
        // question must not wait unseen until it lapses.
        guard content != shownContent || panel?.isVisible != true else { return }
        let isNewQuestion = content.askingRequest != nil && content.askingRequest != shownContent?.askingRequest
        shownContent = content
        let panel = self.panel ?? PairingPromptPanel(notifier: self)
        self.panel = panel
        panel.present()
        if isNewQuestion, let device = prompt.asking, !NSApp.isActive {
            let epoch = identityEpoch
            Task { await notifyAsking(device, epoch: epoch) }
        }
    }

    /// Takes down banners for devices that are no longer waiting, answered
    /// here or ended in maxd.
    private func withdrawSettledBanners() {
        let waiting = Set(([prompt.asking].compactMap { $0 } + prompt.queue).map(\.requestIdentity))
        let settled = banners.keys.filter { !waiting.contains($0) }
        let identifiers = settled.compactMap { banners.removeValue(forKey: $0) }
        guard !identifiers.isEmpty else { return }
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: identifiers)
    }

    /// A banner for a device asking while Max is in the background. Clicking
    /// it brings Max forward, where the panel already waits.
    private func notifyAsking(_ device: PendingDevice, epoch: UUID) async {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        if settings.authorizationStatus == .notDetermined {
            _ = try? await center.requestAuthorization(options: [.alert, .sound])
        }
        guard epoch == identityEpoch, prompt.asking?.requestIdentity == device.requestIdentity else { return }
        let content = UNMutableNotificationContent()
        content.title = String(format: String(localized: "Pair “%@”?"), device.name)
        content.body = String(localized: "Answer in Max on this Mac.")
        content.sound = .default
        content.categoryIdentifier = PairingNotice.notificationCategory
        let request = UNNotificationRequest(
            identifier: "pairing-\(UUID())", content: content, trigger: nil
        )
        do {
            try await center.add(request)
            guard epoch == identityEpoch, prompt.asking?.requestIdentity == device.requestIdentity else {
                center.removeDeliveredNotifications(withIdentifiers: [request.identifier])
                return
            }
            banners[device.requestIdentity] = request.identifier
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

    enum Kind: Equatable { case lapsed, unsent, uncertain }
    let id = UUID()
    let kind: Kind
    let requests: Set<PairingRequestIdentity>
    let text: String
}

/// What the panel shows, to tell a real change from a repeated poll.
private struct PairingPanelContent: Equatable {
    let askingRequest: PairingRequestIdentity?
    let noticeIDs: [UUID]
}

/// The notice for an answer that may not have reached maxd.
private func unsentNotice(_ device: PendingDevice, reason: String) -> PairingNotice {
    PairingNotice(
        kind: .unsent,
        requests: [device.requestIdentity],
        text: String(
            format: String(localized: "Your answer for “%@” may not have reached Max: %@"),
            device.name, reason
        )
    )
}

/// The notice for a device maxd stopped waiting for after an answer that
/// may or may not have arrived.
private func uncertainNotice(_ device: PendingDevice) -> PairingNotice {
    PairingNotice(
        kind: .uncertain,
        requests: [device.requestIdentity],
        text: String(
            format: String(
                localized: "Max no longer waits for “%@”. Check Devices in Settings to see whether it was paired."
            ),
            device.name
        )
    )
}

/// The owner's notice for devices whose request ended unanswered. Names are
/// format arguments, never catalog keys.
private func lapsedNotice(_ devices: [PendingDevice]) -> PairingNotice {
    let names = devices.map { "“\($0.name)”" }.formatted(.list(type: .and))
    return PairingNotice(
        kind: .lapsed,
        requests: Set(devices.map(\.requestIdentity)),
        text: String(
            format: String(
                localized: "The pairing request from %@ ended before it was answered. Pair again from Settings."
            ),
            names
        )
    )
}
