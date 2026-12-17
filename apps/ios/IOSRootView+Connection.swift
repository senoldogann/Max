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
        guard let session = chatSession, case .connected(let client, _) = connection else { return }
        let captured = try? PairedDeviceStore.load()
        let outcome = await chatSceneForeground.start(session)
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
        await restoreConnectedServices(client: client)
    }

    private func restoreConnectedServices(client: MaxClient) async {
        // The connection is usable: reports leave with this client from
        // now on, and the queued ones flush. This runs on launch and on
        // every reconnect that reaches a usable connection; going
        // offline or unavailable takes the client back. The client is
        // handed over here and not inside the task, so a reconnect that
        // loses the connection before the task runs still takes it back.
        reportCenter.connectionUsable(client: client, reportMetricsSupported: chatSession?.supportsReportMetrics ?? false)
        Task { await reportCenter.flushQueued() }
        // Shares drain on every usable connection (task 444): the
        // current-chat target reads the open chat at drain time.
        let session = chatSession
        shareDrain.bind(client: client, currentChat: { [weak session] in
            session?.openConversationID
        })
        Task { await shareDrain.drain() }
        await startOwnerNotes(client: client)
        guard !isLeavingPairing, connection.client === client else { return }
        // The needs-you list and the icon badge follow the same connection.
        await startNeedsYou(client: client)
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
        clearNeedsYou()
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
        push.suspendPermissionPrompt()
        chatSceneForeground.detach()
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
    /// finished, is queued by the machine and run next instead of starting
    /// a second reconnect or being dropped.
    func reconnect(trigger: ReconnectTrigger) async {
        guard !isLeavingPairing,
            case .run = reconnectMachine.apply(.request(trigger))
        else { return }
        await runReconnects(from: trigger)
    }

    /// Runs the attempt the gate has just let through and every trigger
    /// queued behind it. When the last one ends, however it ended, a tap
    /// on the update notice waiting for it gets its turn.
    func runReconnects(from trigger: ReconnectTrigger) async {
        var next: ReconnectTrigger? = trigger
        while let current = next {
            let endedUnavailable = await performReconnect(trigger: current)
            // No await between the attempt's final decision and this
            // finish, so the drop decision cannot go stale (M95).
            next =
                if case .run(let pending) = reconnectMachine.apply(
                    .finish(dropPending: endedUnavailable)
                ) { pending } else { nil }
        }
        openApprovalsIfTapWaits()
    }

    /// Starts a fresh connection unless the old chat just recovered on the
    /// same endpoint and token. Then only the other sessions are rebuilt.
    /// A rejected token still stops the attempt instead of reconnecting
    /// with the same credential. A changed client keeps the existing handover.
    private func performReconnect(trigger: ReconnectTrigger) async -> Bool {
        // A manual retry can make the old watch go live, queuing the
        // engine-back callback while this very attempt is in flight.
        if trigger == .engineBack, let client = connection.client,
            chatSession?.recoveredVersion(for: client, trigger: trigger) != nil
        {
            return false
        }
        let previousPairing = try? PairedDeviceStore.load()
        switch IOSConnection.connect() {
        case .connected(let client, let token):
            return await connectCandidate(
                client, token: token, trigger: trigger, previousPairing: previousPairing
            )
        case .offline:
            // connect() never returns offline; the chat keeps its session.
            return false
        case .unpaired:
            await leavePairing()
            return true
        case .unavailable(let reason, let transition):
            becomeUnavailable(reason: reason, transition: transition)
            return true
        }
    }

    private func connectCandidate(
        _ client: MaxClient, token: String, trigger: ReconnectTrigger,
        previousPairing: PairedCredentials?
    ) async -> Bool {
        guard resolveReconnectCandidate(trigger: trigger, candidateToken: token) == .start else {
            if let previousPairing, client.matchesPairing(previousPairing) {
                recordRejectedPairing(previousPairing)
            }
            becomeUnavailable(
                reason: IOSConnection.tokenRejectedReason, transition: .unavailableTokenRejected
            )
            return true
        }
        let previousChat = chatSession
        let previousPhase = connection.livePhase
        let (landing, current) = await retryCurrentOfflineChat(for: client, trigger: trigger)
        let retained: ChatSession?
        switch landing {
        case .keepOffline:
            return false
        case .retain:
            retained = current
        case .replace:
            retained = nil
        case .endAttempt(let unavailable):
            return unavailable
        }
        let handover = retained == nil ? chatSession?.handover() : nil
        if retained == nil { chatSession?.stopWatching() }
        let sessions = IOSSessions.make(client: client, retainingChat: retained)
        if let handover {
            sessions.chat?.prepare(replacing: handover)
        }
        if retained == nil {
            keepChatLiveBrowser(from: previousChat, in: sessions.chat, phase: previousPhase)
        }
        install(sessions, client: client, token: token)
        if retained != nil {
            await restoreConnectedServices(client: client)
        } else {
            // The replacement still has to do the same probe as a cold start.
            await connectAndStart()
        }
        if case .unavailable = connection { return true }
        if let handover {
            chatSession?.finish(replacing: handover)
        }
        // A drawer still open across this reconnect needs its fresh list.
        await reloadDrawerIfOpen()
        // M95: decide only after the last await, from the state as it
        // stands now (`reconnectEndedUnavailable` in MaxKit).
        var isUnavailable = false
        if case .unavailable = connection { isUnavailable = true }
        return reconnectEndedUnavailable(
            isUnavailable: isUnavailable, isLeavingPairing: isLeavingPairing
        )
    }

    /// Back after offline: the new chat takes over the open browser sheet's
    /// stream from the chat it replaced, before it replaces it, so the
    /// sheet never loses its model, and the stream resumes if it ended.
    private func keepChatLiveBrowser(
        from previous: ChatSession?, in next: ChatSession?, phase: LiveConnectionPhase
    ) {
        guard let previous, let next else { return }
        let open: LiveOpenSurfaces = previous.liveBrowserModel == nil ? [] : .browser
        guard LiveOfflineHold.resumes(from: phase, to: .connected, open: open),
            let model = next.adoptLiveBrowserModel(from: previous)
        else { return }
        Task { await model.resumeAfterReconnect() }
    }

    /// Gives an offline chat one retry on its own watch, then sorts the
    /// result against what changed meanwhile (`offlineRetryLanding`):
    /// leaving pairing during the retry must not reinstall sessions.
    private func retryCurrentOfflineChat(
        for client: MaxClient, trigger: ReconnectTrigger
    ) async -> (OfflineRetryLanding, ChatSession?) {
        guard case .offline(let session, _) = connection, session === chatSession else {
            return (.replace, nil)
        }
        let result = await session.retryOfflineChat(for: client, trigger: trigger)
        var stillOffline = false
        if case .offline = connection { stillOffline = true }
        var isUnavailable = false
        if case .unavailable = connection { isUnavailable = true }
        let landing = offlineRetryLanding(
            result, isCancelled: Task.isCancelled, isLeavingPairing: isLeavingPairing,
            sameChat: session === chatSession, stillOffline: stillOffline, isUnavailable: isUnavailable
        )
        return (landing, session)
    }

    private func install(_ sessions: IOSSessions, client: MaxClient, token: String) {
        push.suspendPermissionPrompt()
        rejectedPairing = nil
        currentToken = token
        self.sessions = sessions
        connection = .connected(client, token)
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
        push.suspendPermissionPrompt()
        clearNeedsYou()
        sessions = IOSSessions(
            chat: session, sideChats: sessions.sideChats,
            goals: nil, feed: nil, ideas: nil
        )
        reportCenter.connectionLost()
        shareDrain.unbind()
        connection = .offline(session, reason)
    }

    /// Drops every session and shows the reason there is no connection,
    /// keeping the transition that decided it so a rejected token can
    /// offer pairing again. Internal: the root view's connection-state
    /// handler routes a mid-session update-needed here too.
    func becomeUnavailable(
        reason: String, transition: ConnectionAttemptTransition?
    ) {
        push.suspendPermissionPrompt()
        chatSession?.stopWatching()
        clearNeedsYou()
        chatSceneForeground.detach()
        sessions = .none
        reportCenter.connectionLost()
        shareDrain.unbind()
        connection = .unavailable(reason, transition)
    }
}
