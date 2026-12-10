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
/// restarted and written a new local token. Each device is asked about at
/// most once: its id is remembered before the alert, and a reconnect keeps
/// the remembered ids. Silence for 120 seconds revokes the device on maxd,
/// so the alert is modal and cannot be left behind a window.
@MainActor
@Observable
final class PairingNotifier {
    private var client: MaxClient?
    private var pollTask: Task<Void, Never>?
    private var seenIDs: Set<Int> = []
    private var failedPolls = 0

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

    /// One poll: connect if needed, then ask about every pending device
    /// never seen before, one alert at a time. A failed poll changes
    /// nothing; after three in a row the next one reconnects first.
    private func pollOnce() async {
        if client == nil {
            if case .ready(_, _, _, let connected) = await MacConnection.connect() {
                client = connected
            } else {
                return
            }
        }
        guard let client else { return }
        let pending: [PendingDevice]
        do {
            pending = try await client.pendingPairings()
            failedPolls = 0
        } catch {
            failedPolls += 1
            if failedPolls >= 3 {
                self.client = nil
                failedPolls = 0
            }
            return
        }
        let fresh = newPendingPairings(seenIDs: seenIDs, pending: pending)
        seenIDs.formUnion(fresh.map(\.id))
        for device in fresh {
            await ask(device, client: client)
        }
    }

    /// The owner's confirmation for one device. The name is shown verbatim,
    /// as an argument to the localized title, never as a catalog key.
    private func ask(_ device: PendingDevice, client: MaxClient) async {
        let alert = NSAlert()
        alert.messageText = String(
            format: String(localized: "Pair “%@”?"), device.name
        )
        let sentence = String(
            localized: "This device will be able to use Max with your accounts."
        )
        if let login = device.tailscaleLogin, !login.isEmpty {
            let reported = String(format: String(localized: "Tailscale reports this login: %@"), login)
            alert.informativeText = "\(reported)\n\n\(sentence)"
        } else {
            alert.informativeText = sentence
        }
        alert.addButton(withTitle: String(localized: "Pair"))
        alert.addButton(withTitle: String(localized: "Don't pair"))
        NSApp.activate()
        let allow = alert.runModal() == .alertFirstButtonReturn
        do {
            try await client.decidePairing(id: device.id, allow: allow)
        } catch {
            // The decision did not reach maxd. Forget the id so the next
            // poll asks again while the device is still pending; maxd
            // revokes it on its own after 120 seconds of silence.
            seenIDs.remove(device.id)
        }
    }
}
