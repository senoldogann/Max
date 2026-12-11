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
        guard active else { return }
        flushPendingPosts()
        // One immediate change poll, so a message that arrived while the
        // app was in the background shows at once, not at the next tick.
        changePollTask = Task { [weak self] in
            await self?.pollChangeOnce()
        }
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
            engineServesChangeToken = info.conversationChange == true
            consecutiveFailures = 0
            await applyConnectionSignal(.reachable, error: nil, saveCache: true)
            flushPendingPosts()
            await pollChangeOnce()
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
            var reloaded = false
            if !transcript.isRunning, let id = conversationID {
                do {
                    let stored = try await client.messages(conversationID: id)
                    transcript = .idle(messages: try stored.map(chatMessage(from:)))
                    restorePendingBubbles()
                    reloaded = true
                } catch {
                    chatCacheLogger.warning(
                        "Couldn't reload the chat after maxd came back: \(error.localizedDescription, privacy: .public)"
                    )
                    return
                }
            }
            connectionState = .live
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
            consecutiveFailures = 0
            if reloaded {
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
