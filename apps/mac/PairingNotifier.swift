import AppKit
import Foundation
import MaxKit
import Observation

/// Polls maxd for devices waiting to pair and asks the owner, app-wide,
/// whether each one may use Max.
///
/// Owned by the app, so polling runs for the life of the app, not of one
/// window: a phone can ask to pair while Settings is closed. It connects on
/// its own and reconnects when polls keep failing, because maxd may have
/// restarted and written a new local token.
///
/// The question is a floating panel, not a modal alert: polling, approval
/// notifications and the rest of the app keep running while it is open.
/// The state machine is MaxKit's pure `applyPendingPairings`; a device
/// whose 120 seconds run out while it is on screen is taken off and the
/// owner is told it lapsed, instead of answering a question maxd no longer
/// asks.
@MainActor
@Observable
final class PairingNotifier {
    /// The device on screen, the queue behind it and every id taken in.
    private(set) var prompt: PairingPromptState = .empty
    /// What the owner should know about a request that ended without their
    /// answer, or an answer that did not reach maxd; nil when nothing.
    private(set) var notice: String?
    /// True while an answer is on its way to maxd; the buttons wait.
    private(set) var isDeciding = false

    private var client: MaxClient?
    private var pollTask: Task<Void, Never>?
    private var failedPolls = 0
    private var panel: PairingPromptPanel?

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

    /// Sends the owner's answer for the device on screen. A 404 means maxd
    /// no longer waits for it, so the owner is told it lapsed. Any other
    /// failure keeps the question on screen with the reason, because the
    /// device is still pending and can be answered again.
    func decide(allow: Bool) async {
        guard let device = prompt.asking, let client, !isDeciding else { return }
        isDeciding = true
        defer { isDeciding = false }
        do {
            try await client.decidePairing(id: device.id, allow: allow)
            notice = nil
            prompt = advancePairingPrompt(prompt)
        } catch where isPairingNoLongerPending(error) {
            notice = lapsedNotice([device])
            prompt = advancePairingPrompt(prompt)
        } catch {
            notice = String(
                format: String(localized: "Your answer for “%@” did not reach Max: %@"),
                device.name, error.localizedDescription
            )
        }
        refreshPanel()
    }

    /// Clears the notice; the panel closes when nothing else is on it.
    func dismissNotice() {
        notice = nil
        refreshPanel()
    }

    /// One poll: connect if needed, then fold maxd's pending list into the
    /// prompt. A failed poll changes nothing; after three in a row the next
    /// one reconnects first.
    private func pollOnce() async {
        if client == nil {
            guard case .ready(_, _, _, let connected) = await MacConnection.connect() else { return }
            client = connected
        }
        guard let client else { return }
        do {
            let pending = try await client.pendingPairings()
            failedPolls = 0
            let update = applyPendingPairings(prompt, pending: pending)
            prompt = update.state
            if !update.lapsed.isEmpty {
                notice = lapsedNotice(update.lapsed)
            }
            refreshPanel()
        } catch {
            failedPolls += 1
            if failedPolls >= 3 {
                self.client = nil
                failedPolls = 0
            }
        }
    }

    /// Shows the panel while there is a question or a notice, and closes it
    /// otherwise. A new question brings Max to the front.
    private func refreshPanel() {
        guard prompt.asking != nil || notice != nil else {
            panel?.close()
            panel = nil
            return
        }
        if panel == nil {
            panel = PairingPromptPanel(notifier: self)
            NSApp.activate()
        }
        panel?.show()
    }
}

/// The owner's notice for devices whose request ended unanswered. Names are
/// format arguments, never catalog keys.
private func lapsedNotice(_ devices: [PendingDevice]) -> String {
    let names = devices.map { "“\($0.name)”" }.formatted(.list(type: .and))
    return String(
        format: String(
            localized: "The pairing request from %@ ended before it was answered. Pair again from Settings."
        ),
        names
    )
}
