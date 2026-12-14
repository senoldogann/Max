import MaxKit
import SwiftUI

/// The live models held through an offline spell: the browser and desktop
/// streams, the client they came from, and what the owner had open.
struct MacLiveModels {
    let live: LiveViewModel
    let desktop: DesktopLiveViewModel
    let client: MaxClient
    let open: LiveOpenSurfaces
}

/// Holding the live view through an offline spell, split out of
/// `MacRootView.swift` so each file stays under the size rule.
extension MacRootView {

    /// The live panel counts as both surfaces while it is on screen: it
    /// shows whichever stream its picker chose.
    var liveOpenSurfaces: LiveOpenSurfaces {
        showInspector && inspectorPanel == .live ? [.browser, .desktop] : []
    }

    /// The live models to keep when maxd stops answering: the ready
    /// connection's, while the owner has the live panel open.
    func liveModelsToHold() -> MacLiveModels? {
        guard case .ready(_, let live, let desktop, _, let client) = connection else { return nil }
        let open = liveOpenSurfaces
        guard LiveOfflineHold.keepsLiveView(open: open, phase: .offline) else { return nil }
        return MacLiveModels(live: live, desktop: desktop, client: client, open: open)
    }

    /// The connection a reconnect lands on. Still offline, the held live
    /// models stay held. Ready on the same maxd and token, the held models
    /// replace the fresh ones, so the panel keeps its stream and its picker
    /// and resumes a stream that ended while maxd was away. Anything else
    /// drops them.
    func adoptingHeldLive(_ next: MacConnection) -> MacConnection {
        guard let held = heldLive else { return next }
        switch next {
        case .offline, .starting:
            return next
        case .ready(let session, _, _, let goals, let client)
        where held.client.servesSameEndpoint(as: client):
            heldLive = nil
            if LiveOfflineHold.resumes(from: .offline, to: .connected, open: held.open) {
                Task {
                    await held.live.resumeAfterReconnect()
                    await held.desktop.resumeAfterReconnect()
                }
            }
            return .ready(session, held.live, held.desktop, goals, client)
        case .ready, .needsUpdate, .unavailable:
            heldLive = nil
            return next
        }
    }

    /// Back after offline: the new chat takes over the open browser
    /// sheet's stream from the chat it replaces, before it replaces it,
    /// so the sheet never loses its model, and the stream resumes if it
    /// ended while maxd was away.
    func keepChatLiveBrowser(into next: MacConnection) {
        guard case .offline(let previous) = connection,
            case .ready(let session, _, _, _, _) = next
        else { return }
        let open: LiveOpenSurfaces = previous.liveBrowserModel == nil ? [] : .browser
        guard LiveOfflineHold.resumes(from: .offline, to: .connected, open: open),
            let model = session.adoptLiveBrowserModel(from: previous)
        else { return }
        Task { await model.resumeAfterReconnect() }
    }
}
