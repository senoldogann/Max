import MaxKit
import SwiftUI

/// Connecting to maxd from the Mac root (task 474): the thin adapter
/// over the shared reconnect machine in MaxKit (task 433).
extension MacRootView {
    /// Whether the owner's retry is running or queued, for its spinner.
    var isRetrying: Bool {
        reconnectMachine.currentRequest?.isRetry == true
            || reconnectMachine.pendingRequest?.isRetry == true
    }

    /// Asks the machine to connect; a request during an attempt queues
    /// behind it instead of dropping (M96).
    func connect(
        request: MacConnectRequest = .connect(recoverOfflineChat: false, retry: false)
    ) async {
        // The screen tour pins a connection screen in test mode (task
        // 665); a retry lands back on the same screen, as a failed retry
        // against a down maxd does.
        if let fixture = MacConnection.tourFixture {
            connection = fixture
            return
        }
        guard case .run(let first) = reconnectMachine.apply(.request(request)) else { return }
        await runConnects(from: first)
    }

    /// Runs the attempt let through and every request queued behind it.
    /// Pending survives an unavailable ending (a new engine or an
    /// erase, not a stale retry); if an engine change cancelled this
    /// task, pending continues in a fresh one.
    private func runConnects(from first: MacConnectRequest) async {
        var next: MacConnectRequest? = first
        while let request = next {
            await performConnect(request)
            guard case .run(let pending) = reconnectMachine.apply(
                .finish(dropPending: false)
            ) else { return }
            if Task.isCancelled {
                Task { await runConnects(from: pending) }
                return
            }
            next = pending
        }
    }

    /// Opens maxd and starts the chat; its first round is the one
    /// version check. Handover is read before and again in
    /// `finishConnect`, so text typed meanwhile is kept. Recovery
    /// resolves against the chat offline at attempt start.
    private func performConnect(_ request: MacConnectRequest) async {
        let previous = connection.session
        let recovery: ChatSession?
        if request.recoversOfflineChat, case .offline(let session) = connection {
            recovery = session
        } else {
            recovery = nil
        }
        let erasedAt = eraseGeneration
        var next = await MacConnection.connect(handover: previous?.handover(), recoveringChat: recovery)
        guard !Task.isCancelled else {
            // A replacement may already be polling; the retained chat must keep watching.
            if let replacement = next.session, replacement !== connection.session {
                replacement.stopWatching()
            }
            return
        }
        guard eraseGeneration == erasedAt else {
            // An erase ran meanwhile; this chat may have loaded and cached the erased one
            // (recheck-386-r2), so its cached transcript is deleted too (recheck-386-r3).
            // The previous chat was already forgotten by `afterOwnerErase()`.
            if let replacement = next.session, replacement !== previous {
                await replacement.forgetAfterOwnerErase()
            }
            return
        }
        // The live models held through the offline spell, and the open
        // browser sheet's stream, carry into the reconnected chat.
        next = adoptingHeldLive(next)
        keepChatLiveBrowser(into: next)
        switch next {
        case .ready(let session, _, _, _, let client):
            // Shares drain on every usable connection (task 444).
            bindShareDrain(client: client, session: session)
            Task { await shareDrain.drain() }
            activitySession = ActivitySession(client: client, limit: 50)
            feedSession = FeedSession(client: client, limit: 50)
            ideasSession = IdeasSession(client: client)
            schedulesSession = SchedulesSession(client: client)
            approvalsSession = ApprovalsSession(client: client)
            // The same sessions on the new client, so a draft typed
            // before the offline spell saves against its base hash.
            if let memoryDocuments {
                memoryDocuments.adopt(client: client)
            } else {
                memoryDocuments = MemoryDocumentsSession(client: client)
            }
            sideChatList = SideChatList(client: client)
        case .offline(let kept) where kept === previous:
            shareDrain.unbind()
            guard connection.session === kept else { return }
            finishConnect(next)
            if kept.isConnected {
                // A watch return arrived during the manual attempt; it
                // queues behind this one and runs next.
                await connect(request: .connect(recoverOfflineChat: true, retry: false))
            }
            return
        case .offline:
            // maxd is only away: the list sessions are kept, so an open
            // editor sheet keeps the draft the owner typed while it
            // restarts (task 304). The next ready connect rebuilds them.
            shareDrain.unbind()
            break
        case .starting, .needsUpdate, .unavailable:
            shareDrain.unbind()
            dropSessions()
        }
        finishConnect(next)
        await reloadSideChats()
    }

    func finishConnect(_ next: MacConnection) {
        let current = connection.session
        let replacement = next.session
        if replacement === current {
            connection = next
            return
        }
        let handover = current?.handover()
        current?.stopWatching()
        connection = next
        if let handover {
            replacement?.finish(replacing: handover)
        }
    }

    /// Runs the launch check again, keeping the offline chat. A second
    /// tap while the retry runs or queues is a no-op.
    func retry() {
        guard !isRetrying else { return }
        Task { await connect(request: .connect(recoverOfflineChat: true, retry: true)) }
    }

    /// Confirms the rail stop through the status poller, which re-reads
    /// the state after the attempt: a disconnect between the dialog and
    /// this confirm, a missing client and a failed request all show as
    /// unconfirmed instead of vanishing (task 728, item 1).
    func stopEverything() {
        Task {
            let outcome = await statusPoller.stopEverything()
            stopResultText = railStopResultText(for: outcome)
        }
    }

    private func railStopResultText(for outcome: StopEverythingOutcome) -> String {
        switch outcome {
        case .stopped(let count):
            return count == 0
                ? String(localized: "Nothing was running.")
                : String(localized: "Stopped \(count) tasks.")
        case .unconfirmed(let message):
            return String(
                localized: "Could not confirm everything stopped. \(message)"
            )
        }
    }

    var isOfflineConnection: Bool {
        if case .offline = connection { return true }
        return false
    }

    /// One connection-state move of the root's chat, whichever
    /// destination is on screen (task 728, item 2).
    func handleConnectionState(_ state: ChatConnectionState) {
        let isReady: Bool
        if case .ready = connection { isReady = true } else { isReady = false }
        switch rootConnectionPromotion(
            isReady: isReady, isOffline: isOfflineConnection, state: state
        ) {
        case .switchToOffline:
            if let session = connection.session {
                switchToOffline(session: session)
            }
        case .reconnect:
            // A stale token needs a fresh client; an update-needed
            // state re-probes into the version gate's screen.
            Task { await connect() }
        case .recoverOfflineChat, .none:
            break
        }
    }
}

extension MacRootView {
    /// Points the app's one share drain at this window's client and
    /// open chat (task 444).
    func bindShareDrain(client: MaxClient, session: ChatSession) {
        shareDrain.bind(client: client, currentChat: { [weak session] in
            session?.openConversationID
        })
    }

    /// The active window owns the drain: rebinds to its client and chat
    /// when the window becomes active and the connection is usable.
    func rebindShareDrain() {
        if case .ready(let session, _, _, _, let client) = connection {
            bindShareDrain(client: client, session: session)
        }
    }
}
