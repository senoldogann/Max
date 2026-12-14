import MaxKit
import SwiftUI

/// The root view's connection logic: the first probe, reconnecting after
/// maxd came back or rejected the token, and the offline and unavailable
/// moves. The decisions are the pure transitions in MaxKit; this is the
/// thin adapter that runs them against the sessions.
extension IOSRootView {

    /// Starts the chat, whose first round is also this connect's one version
    /// check: the chat paints its cached history at once while the version,
    /// the chat list and the cached chat's messages load together. A phone
    /// that cannot reach maxd keeps its cached chat read-only like the Mac,
    /// instead of the sessions' own failures on every tab. A rejected token
    /// or another HTTP answer is unavailable with its reason and drops the
    /// sessions: keeping them would only be rejected again by their first
    /// poll. An engine on another API version is unavailable the same way;
    /// the chat applies nothing from it, as on the Mac.
    func connectAndStart() async {
        chatSession?.setForegroundActive(scenePhase == .active)
        guard let session = chatSession, case .connected(let client, _) = connection else { return }
        let captured = try? PairedDeviceStore.load()
        let outcome = await session.start()
        guard chatSession === session, connection.client === client, !isLeavingPairing else { return }
        // A start a newer selection superseded routes only its update
        // gate: its failure belongs to a check the owner already moved
        // past, and the newer selection owns the connection. A chat it
        // left lost still goes offline; anything else stays usable, and
        // the session's watch drives the next move (task 356).
        if case .superseded(.failure(_)) = outcome {
            if session.connectionState == .lost {
                switchToOffline(session: session, reason: session.lastConnectionError ?? "")
                return
            }
        } else {
            switch outcome.server {
            case .success(let info):
                if let side = updateSide(compatibility(server: info, client: .current)) {
                    becomeUnavailable(
                        reason: IOSConnection.updateReason(side: side),
                        transition: .unavailableUpdateNeeded(side)
                    )
                    return
                }
            case .failure(let error):
                guard await routeStartFailure(error, session: session, client: client, captured: captured)
                else { return }
            }
        }
        // The connection is usable: reports leave with this client from
        // now on, and the queued ones flush. This runs on launch and on
        // every reconnect that reaches a usable connection; going
        // offline or unavailable takes the client back. The client is
        // handed over here and not inside the task, so a reconnect that
        // loses the connection before the task runs still takes it back.
        reportCenter.connectionUsable(client: client)
        Task { await reportCenter.flushQueued() }
        await startOwnerNotes(client: client)
        guard !isLeavingPairing, connection.client === client else { return }
        // Pushes start on every usable connection too, so a token issued
        // while maxd was away is sent on the next one.
        Task { await startPush(client: client) }
    }

    /// Routes a failed start's version check: true when the chat still
    /// opens, false when the root moved offline, to unavailable or to
    /// the pairing wait.
    private func routeStartFailure(
        _ error: any Error, session: ChatSession, client: MaxClient, captured: PairedCredentials?
    ) async -> Bool {
        let transition = resolveConnectionAttempt(outcome: connectionAttemptOutcome(for: error))
        switch transition {
        case .openChat:
            return true
        case .openOffline:
            switchToOffline(session: session, reason: ownerFacingErrorText(for: error))
        case .waitingForPairing:
            await resumePairingWait(captured, client: client)
        case .unavailableTokenRejected:
            if let captured, client.matchesPairing(captured) { recordRejectedPairing(captured) }
            becomeUnavailable(reason: IOSConnection.tokenRejectedReason, transition: transition)
        case .unavailableHTTPError, .unavailableOtherError, .unavailableUpdateNeeded,
            .unavailableTailnet:
            becomeUnavailable(reason: ownerFacingErrorText(for: error), transition: transition)
        }
        return false
    }

    /// A pending credential must not remain attached to any app session.
    private func resumePairingWait(_ captured: PairedCredentials?, client: MaxClient) async {
        guard let captured, client.matchesPairing(captured),
            (try? PairedDeviceStore.load()) == captured
        else {
            becomeUnavailable(reason: IOSConnection.pairingUnreadableReason, transition: nil)
            return
        }
        guard !isLeavingPairing else { return }
        isLeavingPairing = true
        let previous = chatSession
        push.stop()
        ownerNotes = nil
        becomeUnavailable(reason: "", transition: .waitingForPairing)
        await previous?.shutDown()
        guard (try? PairedDeviceStore.load()) == captured else {
            isLeavingPairing = false
            becomeUnavailable(reason: IOSConnection.pairingUnreadableReason, transition: nil)
            return
        }
        onWaitingForPairing(captured)
    }

    /// Keep the exact tuple captured before the rejection. A Keychain read
    /// here could fail while the phone is locked and lose the retry target.
    /// Pair again reads again and only clears a tuple matching this one.
    private func recordRejectedPairing(_ captured: PairedCredentials) {
        guard captured.token == currentToken else { return }
        rejectedPairing = captured
    }

    /// This iPhone is no longer paired. Only one entry point may stop
    /// the chat and hand off to pairing, even when callbacks race.
    func leavePairing() async {
        guard !isLeavingPairing else { return }
        isLeavingPairing = true
        await chatSession?.shutDown()
        onUnpaired()
    }

    /// Retries once when the app comes back to the foreground in the
    /// tailnet-unreachable state, so turning Tailscale on and switching
    /// back to the app is enough. It runs one attempt per activation and
    /// schedules nothing: a device still without Tailscale stays on the
    /// same screen, and the reconnect gate keeps a parallel attempt from
    /// starting.
    func retryTailnetOnForeground() {
        guard case .unavailable(_, .unavailableTailnet) = connection else { return }
        Task { await reconnect(trigger: .engineBack) }
    }

    /// Reconnects after the engine came back or the token was rejected. A
    /// request that arrives while a reconnect is in flight, including one
    /// from the session that reconnect just created before its start
    /// finished, is queued by the gate and run next instead of starting
    /// a second reconnect or being dropped.
    func reconnect(trigger: ReconnectTrigger) async {
        guard !isLeavingPairing, reconnectGate.request(trigger) else { return }
        await runReconnects(from: trigger)
    }

    /// Runs the attempt the gate has just let through and every trigger
    /// queued behind it. When the last one ends, however it ended, a tap
    /// on the update notice waiting for it gets its turn.
    func runReconnects(from trigger: ReconnectTrigger) async {
        var next: ReconnectTrigger? = trigger
        while let current = next {
            let endedUnavailable = await performReconnect(trigger: current)
            next = reconnectGate.finish(endedUnavailable: endedUnavailable)
        }
        openApprovalsIfTapWaits()
    }

    /// One reconnect attempt: a fresh client from the token maxd last
    /// wrote, fresh sessions, the cold-start probe, and the draft the chat
    /// it replaced was holding. After a rejection, a candidate token that
    /// is the very token maxd just rejected stops as unavailable with no new
    /// session, instead of looping through reconnects maxd keeps
    /// rejecting. What the replaced chat hands over (its draft, its notice,
    /// whether the owner was on a new chat) is `ChatSession.handover()`,
    /// prepared before the new chat starts and finished after. Returns
    /// whether the attempt ended unavailable, so a
    /// queued request cannot resurrect the sessions it dropped.
    private func performReconnect(trigger: ReconnectTrigger) async -> Bool {
        let previousPairing = try? PairedDeviceStore.load()
        let handover = chatSession?.handover()
        chatSession?.stopWatching()
        switch IOSConnection.connect() {
        case .connected(let client, let token):
            guard resolveReconnectCandidate(
                trigger: trigger, candidateToken: token
            ) == .start else {
                if let previousPairing, client.matchesPairing(previousPairing) {
                    recordRejectedPairing(previousPairing)
                }
                becomeUnavailable(
                    reason: IOSConnection.tokenRejectedReason,
                    transition: .unavailableTokenRejected
                )
                return true
            }
            rejectedPairing = nil
            currentToken = token
            let sessions = IOSSessions.make(client: client)
            if let handover {
                sessions.chat?.prepare(replacing: handover)
            }
            chatSession = sessions.chat
            sideChatList = sessions.sideChats
            goalsSession = sessions.goals
            feedSession = sessions.feed
            ideasSession = sessions.ideas
            connection = .connected(client, token)
        case .offline:
            // connect() never returns offline; the chat keeps its session.
            break
        case .unpaired:
            await leavePairing()
            return true
        case .unavailable(let reason, let transition):
            becomeUnavailable(reason: reason, transition: transition)
            return true
        }
        // The same probe as a cold start: a maxd that still fails leaves
        // the app unavailable with its way back, instead of a chat that
        // shows the error and never recovers.
        await connectAndStart()
        if case .unavailable = connection {
            return true
        }
        if let handover {
            chatSession?.finish(replacing: handover)
        }
        // The drawer may still be open across the reconnect, and it now
        // reads a fresh, empty list: fill it instead of making the owner
        // close and open the drawer.
        await reloadDrawerIfOpen()
        return false
    }

    /// Moves a live chat that lost maxd to the offline state: the other tabs
    /// show why they have nothing, and the chat keeps its session, so the
    /// draft and the transcript survive the move.
    ///
    /// The side chat list is kept too. It holds the outcome of work that
    /// was in flight when the connection dropped, such as a delete that
    /// failed: that error lands on the list the drawer still reads, instead
    /// of on an object nothing shows any more. The drawer hides the rows
    /// itself while the Mac is out of reach.
    func switchToOffline(session: ChatSession, reason: String) {
        goalsSession = nil
        feedSession = nil
        ideasSession = nil
        reportCenter.connectionLost()
        connection = .offline(session, reason)
    }

    /// Drops every session and shows the reason there is no connection,
    /// keeping the transition that decided it so a rejected token can
    /// offer pairing again. Internal: the root view's connection-state
    /// handler routes a mid-session update-needed here too.
    func becomeUnavailable(
        reason: String, transition: ConnectionAttemptTransition?
    ) {
        chatSession?.stopWatching()
        chatSession = nil
        sideChatList = nil
        goalsSession = nil
        feedSession = nil
        ideasSession = nil
        reportCenter.connectionLost()
        connection = .unavailable(reason, transition)
    }
}
