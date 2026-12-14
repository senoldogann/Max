import MaxKit
import SwiftUI

/// The live models the chat's inspector shows: the browser and desktop
/// streams, and the client the other panels load from.
struct MacLiveModels {
    let live: LiveViewModel
    let desktop: DesktopLiveViewModel
    let client: MaxClient
    /// What the owner had open when these were held through offline.
    var open: LiveOpenSurfaces = []
}

/// The chat column, live or offline, with its inspector. Live and offline
/// are one view, so losing maxd keeps the chat and, while the live panel
/// is open, the panel and its streams: they keep retrying with their
/// backoff and show that they are reconnecting, and the same models
/// resume when maxd is back (`LiveOfflineHold`).
extension MacRootView {

    @ViewBuilder
    var chatColumn: some View {
        if let session = connection.session {
            let models = chatLiveModels
            // The large mascot goes where the window's state puts it: the
            // inspector header while that panel is open, else the middle
            // of an empty chat (task 537).
            let placement = chatMascotPlacement(
                isChatShown: selection == .chat,
                inspectorIsOpen: models != nil && showInspector,
                showsEmptyChat: session.showsEmptyChat
            )
            ChatScreen(session: session, showsEmptyChatMascot: placement == .emptyChat)
                .onChange(of: session.connectionState) { _, state in
                    chatConnectionChanged(session: session, state: state)
                }
                // Offline, the chat's own retry line can reach maxd again:
                // the root then reconnects fully so Goals and Live come back.
                .onChange(of: session.isConnected) { _, connected in
                    if connected, case .offline = connection { Task { await connect() } }
                }
                .onChange(of: liveOpenSurfaces) { _, open in
                    // Closing the panel while offline stops it for good.
                    if case .offline = connection,
                        !LiveOfflineHold.keepsRetrying(ownerClosed: open.isEmpty, phase: .offline)
                    {
                        heldLive = nil
                    }
                }
                .toolbar {
                    if models != nil {
                        ToolbarItem(placement: .primaryAction) {
                            inspectorToggle
                        }
                    }
                }
                .inspector(isPresented: inspectorBinding(shown: models != nil)) {
                    if let models {
                        MacInspector(
                            panel: $inspectorPanel,
                            isShown: showInspector,
                            live: models.live,
                            desktop: models.desktop,
                            client: models.client,
                            approvalsSession: approvalsSession,
                            chatSession: session,
                            highlightedApprovalID: highlightedApprovalID
                        )
                        .inspectorColumnWidth(min: 300, ideal: 360)
                    }
                }
        }
    }

    /// The live models for the chat: the connection's while ready, the
    /// held ones while offline, none otherwise.
    private var chatLiveModels: MacLiveModels? {
        switch connection {
        case .ready(_, let live, let desktop, _, let client):
            return MacLiveModels(live: live, desktop: desktop, client: client)
        case .offline:
            return heldLive
        case .starting, .needsUpdate, .unavailable:
            return nil
        }
    }

    /// The live panel counts as both surfaces while it is on screen: it
    /// shows whichever stream its picker chose.
    var liveOpenSurfaces: LiveOpenSurfaces {
        showInspector && inspectorPanel == .live ? [.browser, .desktop] : []
    }

    /// The inspector shows only with live models to show; hiding it for
    /// lack of them leaves the owner's choice alone for when they return.
    private func inspectorBinding(shown: Bool) -> Binding<Bool> {
        Binding(
            get: { shown && showInspector },
            set: { showInspector = $0 }
        )
    }

    private func chatConnectionChanged(session: ChatSession, state: ChatConnectionState) {
        switch state {
        case .lost:
            if case .ready = connection { switchToOffline(session: session) }
        case .staleToken:
            Task { await connect() }
        case .updateNeeded:
            // Re-probing lands on the needs-update screen the version gate
            // shows, naming the side to update.
            Task { await connect() }
        case .live:
            break
        }
    }

    /// Shows or hides the inspector; the badge counts approvals waiting.
    private var inspectorToggle: some View {
        Button {
            toggleInspector()
        } label: {
            Label {
                Text(showInspector ? "Hide panel" : "Show panel")
            } icon: {
                MaxIcon.panelRight.image
            }
        }
        .keyboardShortcut("i", modifiers: [.command, .option])
        .help(showInspector ? "Hide panel" : "Show panel")
        .accessibilityIdentifier(showInspector ? "inspector-hide" : "inspector-show")
        .badge(approvalNotifier.pendingCount)
    }

    // MARK: - Holding the live view through offline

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
