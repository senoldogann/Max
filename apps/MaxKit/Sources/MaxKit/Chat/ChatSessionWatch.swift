import Foundation

/// A verified legacy response may omit the hint. An unverified session
/// must never offer a notification permission on that basis.
public enum PushAvailability: Equatable, Sendable {
    case unverified
    case verified(Bool?)

    public var permitsPrompt: Bool {
        if case .verified(let available) = self { return available != false }
        return false
    }
}

/// A chat session's lifecycle: in use, replaced by the root, or shut
/// down for good. One value, where three flags once encoded it
/// (task 430).
enum ChatSessionLifecycle: Equatable {
    case active
    /// The root replaced this session: it never watches, follows a
    /// reply or posts again.
    case discarded
    /// `shutDown()` ran: discarded, and it writes no cache after it.
    case shutDown
}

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
        // The mode may have been toggled on another device while the
        // app was away; the composer's pill refetches at once
        // (task 830).
        Task { [weak self] in
            await self?.refreshNeverAsk(force: true)
        }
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
    /// so opening another chat never starts a second watch, and so is any
    /// call on a discarded session.
    public func startWatching() {
        guard watchTask == nil, !isDiscarded else { return }
        watchTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                if self.isForegroundActive {
                    await self.pollOnce()
                }
                try? await Task.sleep(for: self.watchInterval)
            }
        }
    }

    /// Stops the connection watch and discards the session. Every caller,
    /// the roots and `MacConnection`, calls this on a session it is
    /// replacing or dropping: it never polls, follows a reply or posts
    /// again, and a load still in flight applies nothing, even one that
    /// would otherwise start a new chat or its watch.
    public func stopWatching() {
        // A shut-down session stays shut down; discarding never
        // downgrades it back to merely discarded.
        if lifecycle == .active { lifecycle = .discarded }
        invalidateSkillScope()
        // The chips and their bytes hand over to the replacing
        // session; only this session's uploads stop, so the same
        // chip is never uploading from two sessions at once.
        for task in attachmentTasks.values { task.cancel() }
        attachmentTasks = [:]
        // A discarded session never keeps the microphone: a held start
        // abandons and a running capture stops (task 728).
        dictation.cancel()
        watchTask?.cancel()
        watchTask = nil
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
    func pollOnce() async {
        pushVersionProbe += 1
        let probe = pushVersionProbe
        do {
            let info = try await client.serverInfo()
            guard !isDiscarded else { return }
            if let side = updateSide(compatibility(server: info, client: .current)) {
                consecutiveFailures = 0
                updateSkillCapability(false)
                engineHasAttachments = false
                await applyConnectionSignal(
                    .updateNeeded(side),
                    error: MaxClientError.updateNeeded(body: ""),
                    saveCache: true
                )
                return
            }
            engineHasQueue = info.chatQueue == true
            updateSkillCapability(info.supportsSkills)
            engineServesChangeToken = info.supports(.conversationChange)
            if probe == pushVersionProbe {
                verifiedPushAvailability = .verified(info.effectivePushAvailable)
            }
            engineHasMessageEdit = info.features.map { $0.contains(EngineFeature.messageEdit.rawValue) }
            engineHasScheduleHomeChat = info.features.map {
                $0.contains(EngineFeature.scheduleHomeChat.rawValue)
            }
            engineHasLiveRemoteInput = info.features.map {
                $0.contains(EngineFeature.liveRemoteInput.rawValue)
            }
            cardImages.record(engine: info)
            recordAttachmentCapability(engine: info)
            engineInfo = info
            if let liveBrowserModel {
                syncLiveControl(to: liveBrowserModel)
            }
            consecutiveFailures = 0
            markReached(at: .now)
            await applyConnectionSignal(
                .reachable, error: nil, saveCache: true, authenticatedVersion: info
            )
            flushPendingPosts()
            await pollChangeOnce()
            // Throttled inside: a Never ask toggle elsewhere reaches
            // the composer's pill without polling the policy route
            // at the watch's rate (task 830). Last, so a slow policy
            // answer never delays the connection signal above.
            await refreshNeverAsk()
        } catch {
            guard !isDiscarded else { return }
            if probe == pushVersionProbe { verifiedPushAvailability = .unverified }
            if let clientError = error as? MaxClientError,
                case .updateNeeded(let body) = clientError
            {
                consecutiveFailures = 0
                await applyConnectionSignal(
                    .updateNeeded(
                        updateNeededSide(body: body, client: .current)
                    ),
                    error: error, saveCache: true
                )
            } else if (error as? MaxClientError) == .deviceTokenRejected {
                consecutiveFailures = 0
                await applyConnectionSignal(.unauthorized, error: error, saveCache: true)
            } else if case .http(401, _) = error as? MaxClientError {
                // A gateway's 401 neither proves a revoked token nor
                // authenticates the engine's return.
                return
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
    /// carries the rest. See `returnLive()` for a chat that is gone or
    /// keeps failing. `saveCache` says whether the transcript on screen
    /// may be saved: a send whose message never reached maxd passes false,
    /// so the unsent message is never stored as history.
    func applyConnectionSignal(
        _ signal: ConnectionSignal, error: Error?, saveCache: Bool,
        authenticatedVersion: VersionOut? = nil
    ) async {
        let previous = connectionState
        let next = resolveConnectionTransition(state: previous, signal: signal)
        // The comparison is on the one connection value, not on
        // reachability alone: a failed start is reachable but not
        // connected, and a loss with no cache is lost but not yet
        // read-only, so both still transition here (task 430).
        let nextConnection: ChatSessionConnection = switch next {
        case .live: .live
        case .lost: .lost(readOnly: true)
        case .staleToken: .staleToken
        case .updateNeeded(let side): .updateNeeded(side)
        }
        if next != .live {
            pushVersionProbe += 1
            verifiedPushAvailability = .unverified
        }
        guard nextConnection != connection else { return }
        if next != .live { invalidateSkillScope() }
        switch next {
        case .live:
            let recovery = previous == .lost ? authenticatedVersion : nil
            guard await returnLive(authenticatedVersion: recovery) else { return }
        case .lost:
            revealInterruptedReply()
            authenticatedRecovery = nil
            reloadFailures = nil
            connection = .lost(readOnly: true)
            cacheSavedAt = .now
            lastConnectionError = error.map(ownerFacingErrorText(for:))
            lastUnreachableReason = error.map(unreachableReason(for:))
            if saveCache {
                writeCache()
            }
        case .staleToken:
            authenticatedRecovery = nil
            connection = .staleToken
            cacheSavedAt = .now
            lastConnectionError = error.map(ownerFacingErrorText(for:))
            lastUnreachableReason = nil
        case .updateNeeded(let side):
            authenticatedRecovery = nil
            connection = .updateNeeded(side)
            cacheSavedAt = .now
            // The sentence names the side to update, from the version
            // comparison or the 426 body that brought the signal.
            lastConnectionError = updateNeededMessage(side: side)
            lastUnreachableReason = nil
            if saveCache {
                writeCache()
            }
        }
        // The trail keeps the transition with a fixed reason naming the
        // signal, never the error's words; recording a connection event
        // also writes the diagnostics snapshot. A step inside one
        // reachability (a loss becoming read-only) is no transition.
        guard next != previous else { return }
        await client.diagnostics.record(
            .connection(
                at: .now, from: ReportConnection(previous), to: ReportConnection(next),
                reason: Self.connectionReason(signal)
            )
        )
    }

    /// The return from a lost engine: the reload, then the flags. A chat
    /// that is gone is left with the notice, then the session goes live;
    /// it is never loaded again. A chat whose reload keeps failing with an
    /// answer from maxd stops the retries after `reloadAttemptLimit`
    /// attempts and goes live as it is: the roots then replace the session
    /// and its start shows the failure the normal way.
    /// Only one return runs at a time: a second one while the first is
    /// still leaving a chat waits for the next poll. Returns false when the
    /// return is abandoned and nothing changed.
    private func returnLive(authenticatedVersion: VersionOut?) async -> Bool {
        guard !isReturningLive else { return false }
        isReturningLive = true
        defer { isReturningLive = false }
        let reload = await reloadAfterReconnect()
        switch reload {
        case .abandoned:
            return false
        case .gone(let id):
            // Finish leaving the deleted chat before the roots see it live.
            await leaveDeletedChat(id: id)
            guard !isDiscarded else { return false }
            becomeLive(after: authenticatedVersion)
        case .gaveUp:
            reloadFailures = nil
            becomeLive()
            followQueuedReplies()
            flushPendingPosts()
        case .reloaded:
            reloadFailures = nil
            becomeLive(after: authenticatedVersion)
            writeCache()
            followQueuedReplies()
            flushPendingPosts()
        case .kept:
            becomeLive(after: authenticatedVersion)
            followQueuedReplies()
            flushPendingPosts()
        }
        return true
    }

    /// The flags of a chat that reaches maxd again.
    private func becomeLive(after version: VersionOut? = nil) {
        if transcript.interruptedReplyID != nil { transcript.interruptedReplyID = nil }
        authenticatedRecovery = version
        connection = .live
        cacheSavedAt = nil
        lastConnectionError = nil
        lastUnreachableReason = nil
        consecutiveFailures = 0
    }

    /// The reload coming back from a lost engine needs: the open chat's
    /// stored messages in place of what it showed, with its pending bubbles
    /// restored. A running transcript is left alone, before the fetch and
    /// after it, because its own stream carries the rest. A fetch that ends
    /// after another chat was selected abandons the return and changes
    /// nothing: a newer selection's own load sets the screen, the flags and
    /// the cache. Where that selection set no flags of its own, the chat
    /// stays read-only until the next poll's reachable signal retries the
    /// return, about two seconds later; that wait is accepted (task 356).
    /// A fetch that fails is sorted by `reloadFailed(_:id:)`.
    private func reloadAfterReconnect() async -> ReconnectReload {
        guard !transcript.isRunning, let id = conversationID else { return .kept }
        let ticket = continuingTicket()
        let stored: [ChatMessage]
        do {
            stored = try chatMessages(from: try await client.messages(conversationID: id))
        } catch {
            guard applies(ticket) else {
                dropStaleLoad("reload after reconnect", failure: error)
                return .abandoned
            }
            chatCacheLogger.warning(
                "Couldn't reload the chat after maxd came back: \(ownerFacingErrorText(for: error), privacy: .public)"
            )
            return await reloadFailed(error, id: id)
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

    /// What a failed reload of the open chat does: a gone chat is left, a
    /// transient failure is retried on the next poll, a rejected token or
    /// another API version takes its own connection state, and any other
    /// answer is retried until `reloadAttemptLimit` failures in a row.
    private func reloadFailed(_ error: any Error, id: String) async -> ReconnectReload {
        switch chatLoadFailure(for: error) {
        case .gone:
            return .gone(id)
        case .transient:
            return .abandoned
        case .unauthorized:
            await applyConnectionSignal(.unauthorized, error: error, saveCache: true)
            return .abandoned
        case .updateNeeded(let side):
            await applyConnectionSignal(.updateNeeded(side), error: error, saveCache: true)
            return .abandoned
        case .persistent:
            let failures = countingReloadFailure(reloadFailures, conversationID: id)
            reloadFailures = failures
            guard failures.count >= Self.reloadAttemptLimit else { return .abandoned }
            return .gaveUp
        }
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
    /// maxd no longer has the open chat.
    case gone(String)
    /// The reload failed `reloadAttemptLimit` times in a row with an
    /// answer from maxd: the return goes ahead without it.
    case gaveUp
}
