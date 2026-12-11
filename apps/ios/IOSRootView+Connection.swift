import MaxKit
import SwiftUI

/// The root view's connection logic: the first probe, reconnecting after
/// maxd came back or rejected the token, and the offline and unavailable
/// moves. The decisions are the pure transitions in MaxKit; this is the
/// thin adapter that runs them against the sessions.
extension IOSRootView {

    /// Probes the engine before the chat opens, so a phone that cannot reach
    /// maxd shows its cached chat read-only like the Mac, instead of the
    /// sessions' own failures on every tab. A rejected token or another
    /// HTTP answer is unavailable with its reason and starts no session:
    /// starting one would only be rejected again by its first poll. An
    /// engine on another API version is unavailable the same way, before
    /// any history or approval loads, as on the Mac.
    func connectAndStart() async {
        chatSession?.setForegroundActive(scenePhase == .active)
        if case .connected(let client, _) = connection, let session = chatSession {
            do {
                let server = try await client.serverInfo()
                if let side = updateSide(compatibility(server: server, client: .current)) {
                    becomeUnavailable(
                        reason: IOSConnection.updateReason(side: side, engineAPIVersion: server.apiVersion),
                        transition: .unavailableUpdateNeeded(side)
                    )
                    return
                }
            } catch {
                let transition = resolveConnectionAttempt(
                    outcome: connectionAttemptOutcome(for: error)
                )
                switch transition {
                case .openChat:
                    break
                case .openOffline:
                    switchToOffline(session: session, reason: ownerFacingErrorText(for: error))
                case .unavailableTokenRejected:
                    becomeUnavailable(
                        reason: IOSConnection.tokenRejectedReason,
                        transition: transition
                    )
                    return
                case .unavailableHTTPError, .unavailableOtherError, .unavailableUpdateNeeded,
                    .unavailableTailnet:
                    becomeUnavailable(
                        reason: ownerFacingErrorText(for: error), transition: transition
                    )
                    return
                }
            }
        }
        // The connection is usable: flush the problem-report outbox.
        // This runs on launch and on every reconnect that reaches a
        // usable connection, which is when queued reports can leave.
        if case .connected(let client, _) = connection {
            Task { await reportCenter.flush(client: client) }
        }
        await chatSession?.start()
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
        guard reconnectGate.request(trigger) else { return }
        var next: ReconnectTrigger? = trigger
        while let current = next {
            let endedUnavailable = await performReconnect(trigger: current)
            next = reconnectGate.finish(endedUnavailable: endedUnavailable)
        }
    }

    /// One reconnect attempt: a fresh client from the token maxd last
    /// wrote, fresh sessions, the cold-start probe, and the draft the chat
    /// it replaced was holding. After a rejection, a candidate token that
    /// is the very token maxd just rejected stops as unavailable with no new
    /// session, instead of looping through reconnects maxd keeps
    /// rejecting. Returns whether the attempt ended unavailable, so a
    /// queued request cannot resurrect the sessions it dropped.
    private func performReconnect(trigger: ReconnectTrigger) async -> Bool {
        let draft = chatSession?.draft
        let dictated = chatSession?.draftIsDictated == true
        chatSession?.stopWatching()
        switch IOSConnection.connect() {
        case .connected(let client, let token):
            guard resolveReconnectCandidate(
                trigger: trigger, candidateToken: token
            ) == .start else {
                becomeUnavailable(
                    reason: IOSConnection.tokenRejectedReason,
                    transition: .unavailableTokenRejected
                )
                return true
            }
            currentToken = token
            chatSession = ChatSession(
                client: client, speaker: ReplySpeaker(), cacheStore: .inCachesDirectory()
            )
            sideChatList = SideChatList(client: client)
            goalsSession = GoalsSession(client: client)
            feedSession = FeedSession(client: client, limit: 50)
            ideasSession = IdeasSession(client: client)
            connection = .connected(client, token)
        case .offline:
            // connect() never returns offline; the chat keeps its session.
            break
        case .unpaired:
            onUnpaired()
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
        if let draft, !draft.isEmpty {
            chatSession?.restoreDraft(draft, dictated: dictated)
        }
        return false
    }

    /// Moves a live chat that lost maxd to the offline state: the other tabs
    /// show why they have nothing, and the chat keeps its session, so the
    /// draft and the transcript survive the move.
    func switchToOffline(session: ChatSession, reason: String) {
        sideChatList = nil
        goalsSession = nil
        feedSession = nil
        ideasSession = nil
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
        connection = .unavailable(reason, transition)
    }
}
