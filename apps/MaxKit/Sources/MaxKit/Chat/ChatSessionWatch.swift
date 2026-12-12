import Foundation

/// The connection watch on `ChatSession`: the poll that notices a lost
/// engine while the chat is open, and the flags and reload its transitions
/// need. The state it shares with the session is internal to MaxKit.
extension ChatSession {

    /// Whether the app is in the foreground, for the connection watch. The
    /// roots set this from the scene phase; the watch pauses while the app
    /// is not active, so a backgrounded app sends no polls.
    public func setForegroundActive(_ active: Bool) {
        isForegroundActive = active
        if active { flushPendingPosts() }
    }

    /// Starts the connection watch, once. While the app is in the foreground
    /// it polls the engine's authenticated version route: a dropped event
    /// stream takes too long to notice on its own, because it retries for
    /// about eight seconds first, and the public health route answers
    /// unpaired devices too, so it is never polled. Later calls are no-ops,
    /// so opening another chat never starts a second watch.
    public func startWatching() {
        guard watchTask == nil else { return }
        acceptsPosts = true
        watchTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                if self.isForegroundActive {
                    await self.pollOnce()
                }
                try? await Task.sleep(for: Self.watchPollInterval)
            }
        }
    }

    /// Stops the connection watch. The roots call this before replacing the
    /// session, so a discarded session polls no more.
    public func stopWatching() {
        watchTask?.cancel()
        watchTask = nil
        acceptsPosts = false
        detachReply()
    }

    /// One watch poll: the authenticated version route, the lightest call
    /// the apps already use. An answer from maxd means it is up, even a
    /// 500. A transport failure counts against it, and so do the answers
    /// that come from in front of maxd or from a maxd on its way down: the
    /// tailnet proxy's 502 and 504 for a stopped engine, and maxd's own 503
    /// while it stops. A 401 means the token is no longer accepted. An engine that now speaks another API
    /// version — upgraded or rolled back mid-session, so protected calls
    /// answer 426 — is the update-needed state the version gate shows at
    /// connect, never a live chat polling into refusals.
    private func pollOnce() async {
        do {
            let info = try await client.serverInfo()
            if let side = updateSide(compatibility(server: info, client: .current)) {
                consecutiveFailures = 0
                await applyConnectionSignal(
                    .updateNeeded(side),
                    error: MaxClientError.updateNeeded(body: ""),
                    saveCache: true
                )
                return
            }
            engineHasQueue = info.chatQueue == true
            consecutiveFailures = 0
            await applyConnectionSignal(.reachable, error: nil, saveCache: true)
            flushPendingPosts()
        } catch {
            if let clientError = error as? MaxClientError,
                case .updateNeeded = clientError
            {
                consecutiveFailures = 0
                await applyConnectionSignal(
                    .updateNeeded(.app), error: error, saveCache: true
                )
            } else if let clientError = error as? MaxClientError,
                case .http(let statusCode, _) = clientError,
                statusCode == 401
            {
                consecutiveFailures = 0
                await applyConnectionSignal(.unauthorized, error: error, saveCache: true)
            } else if isConnectionError(error) || isEngineStopping(error) {
                consecutiveFailures += 1
                if consecutiveFailures >= Self.lostAfterFailures {
                    await applyConnectionSignal(.unreachable, error: error, saveCache: true)
                }
            } else {
                consecutiveFailures = 0
                await applyConnectionSignal(.reachable, error: nil, saveCache: true)
            }
        }
    }

    /// Applies one connection signal: the pure transition, the flags the
    /// screen reads, and the cache or reload the transition needs.
    ///
    /// Coming back reloads the conversation first, so a reload that fails
    /// keeps the chat read-only and the next poll retries the return; a run
    /// that is still streaming is left alone, because its own stream
    /// carries the rest. `saveCache` says whether the transcript on screen
    /// may be saved: a send whose message never reached maxd passes false,
    /// so the unsent message is never stored as history.
    func applyConnectionSignal(
        _ signal: ConnectionSignal, error: Error?, saveCache: Bool
    ) async {
        let previous = connectionState
        let next = resolveConnectionTransition(state: previous, signal: signal)
        guard next != previous else { return }
        switch next {
        case .live:
            let reload = await reloadAfterReconnect()
            guard reload != .abandoned else { return }
            connectionState = .live
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
            consecutiveFailures = 0
            if reload == .reloaded {
                writeCache()
            }
            followQueuedReplies()
            flushPendingPosts()
        case .lost:
            connectionState = .lost
            isConnected = false
            isReadOnly = true
            cacheSavedAt = .now
            lastConnectionError = error.map(ownerFacingErrorText(for:))
            if saveCache {
                writeCache()
            }
        case .staleToken:
            connectionState = .staleToken
            isConnected = false
            isReadOnly = true
            cacheSavedAt = .now
            lastConnectionError = error.map(ownerFacingErrorText(for:))
        case .updateNeeded(let side):
            connectionState = .updateNeeded(side)
            isConnected = false
            isReadOnly = true
            cacheSavedAt = .now
            // The sentence names the side to update; a 426's own words
            // only ever name this app, which is wrong for an old engine.
            lastConnectionError = updateNeededMessage(side: side)
            if saveCache {
                writeCache()
            }
        }
        // The trail keeps the transition with a fixed reason naming the
        // signal, never the error's words; recording a connection event
        // also writes the diagnostics snapshot.
        await client.diagnostics.record(
            .connection(
                at: .now, from: ReportConnection(previous), to: ReportConnection(next),
                reason: Self.connectionReason(signal)
            )
        )
    }

    /// The reload coming back from a lost engine needs: the open chat's
    /// stored messages in place of what it showed, with its pending bubbles
    /// restored. A running transcript is left alone, before the fetch and
    /// after it, because its own stream carries the rest. A fetch that
    /// fails, or that ends after another chat was selected, abandons the
    /// return and changes nothing: the next poll retries, and a newer
    /// selection's own load sets the screen, the flags and the cache.
    private func reloadAfterReconnect() async -> ReconnectReload {
        guard !transcript.isRunning, let id = conversationID else { return .kept }
        let ticket = continuingTicket()
        let stored: [ChatMessage]
        do {
            stored = try await client.messages(conversationID: id).map(chatMessage(from:))
        } catch {
            guard applies(ticket) else {
                dropStaleLoad("reload after reconnect", failure: error)
                return .abandoned
            }
            chatCacheLogger.warning(
                "Couldn't reload the chat after maxd came back: \(ownerFacingErrorText(for: error), privacy: .public)"
            )
            return .abandoned
        }
        guard applies(ticket) else {
            dropStaleLoad("reload after reconnect", failure: nil)
            return .abandoned
        }
        guard !transcript.isRunning else { return .kept }
        transcript = .idle(messages: stored)
        restorePendingBubbles()
        return .reloaded
    }

    /// The fixed reason a connection transition records for one signal.
    private static func connectionReason(_ signal: ConnectionSignal) -> String {
        switch signal {
        case .reachable: return "reachable"
        case .unreachable: return "unreachable"
        case .unauthorized: return "unauthorized"
        case .updateNeeded: return "update_needed"
        }
    }
}

/// What the reload on a return from a lost engine did.
private enum ReconnectReload: Equatable {
    /// The stored messages replaced the transcript; the cache follows.
    case reloaded
    /// The transcript stayed: nothing to reload, or a reply is running.
    case kept
    /// The return is not applied: the fetch failed, or it is stale.
    case abandoned
}
