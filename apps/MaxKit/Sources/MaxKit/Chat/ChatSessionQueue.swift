import Foundation

extension ChatSession {
    func loadPendingPosts() async {
        guard !loadedPendingPosts else { return }
        guard let directory = cacheStore?.pendingDirectory else {
            loadedPendingPosts = true
            return
        }
        let scope = await client.pendingChatScope()
        guard !loadedPendingPosts else { return }
        let store = PendingChatStore(directory: directory.appendingPathComponent(scope, isDirectory: true))
        pendingStore = store
        do {
            posts = try store.load()
            loadedPendingPosts = true
        } catch {
            // Do not replace an unreadable journal or submit from an unknown state.
            chatCacheLogger.warning("Could not read the pending message journal")
        }
    }

    /// Accept another message while a reply is active without resetting that reply.
    ///
    /// A new chat has no conversation yet: the first send creates it, so a
    /// chat the owner never sends in never reaches maxd or the drawer.
    public func send(spoken: Bool, language: String) async {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isReadOnly else { return }
        let conversationID: String
        do {
            guard let ensured = try await ensureConversationID() else { return }
            conversationID = ensured
        } catch {
            if isConnectionError(error) {
                await applyConnectionSignal(.unreachable, error: error, saveCache: false)
                return
            }
            transcript.failure = ownerFacingErrorText(for: error)
            return
        }
        await loadPendingPosts()
        guard self.conversationID == conversationID,
              draft.trimmingCharacters(in: .whitespacesAndNewlines) == text, !isReadOnly
        else { return }
        guard loadedPendingPosts else {
            transcript.failure = pendingSaveError()
            return
        }
        let retry = retryPost
        let post = PendingChatSend(
            id: retry?.text == text && retry?.conversationID == conversationID
                ? (retry?.id ?? UUID()) : UUID(),
            conversationID: conversationID, text: text, date: retry?.date ?? .now,
            spokenLanguage: spoken ? language : nil, dictated: draftIsDictated
        )
        do {
            try pendingStore?.save(post)
        } catch {
            transcript.failure = pendingSaveError()
            return
        }
        if let retry {
            if retry.id != post.id { acknowledgePending(retry.id) }
            posts.removeAll { $0.id == retry.id }
            transcript.messages.removeAll { $0.id == retry.id }
        }
        retryPost = nil
        restoreDraft("", dictated: false)
        transcript = queuingOwnerMessage(id: post.id, text: text, at: post.date, in: transcript)
        posts.append(post)
        flushPendingPosts()
    }

    func restorePendingBubbles() {
        for post in posts where post.conversationID == conversationID {
            if transcript.messages.contains(where: { $0.id == post.id && $0.runID != nil }) {
                acknowledgePending(post.id)
                continue
            }
            if !transcript.messages.contains(where: { $0.id == post.id }) {
                transcript = queuingOwnerMessage(id: post.id, text: post.text, at: post.date, in: transcript)
            }
            if post.phase == .review || (post.phase == .postedWithID && engineHasQueue == false) {
                markPendingForReview(post)
            }
        }
    }

    /// Drops the deleted chat's unaccepted sends, journal included, so the
    /// queue never posts into a conversation maxd no longer has.
    func dropPendingPosts(conversationID id: String) {
        for post in posts where post.conversationID == id {
            acknowledgePending(post.id)
        }
        if retryPost?.conversationID == id {
            retryPost = nil
        }
    }

    func reviewPendingMessage(_ id: UUID) {
        guard draft.isEmpty, !isReadOnly,
              let post = posts.first(where: { $0.id == id && $0.conversationID == conversationID })
        else { return }
        restoreDraft(post.text, dictated: post.dictated)
        retryPost = post
    }

    func flushPendingPosts() {
        guard postTask == nil, !isReadOnly, acceptsPosts, isForegroundActive,
              let engineHasQueue, let post = posts.first(where: { $0.phase.mayPost(queueSupported: engineHasQueue) })
        else { return }
        if !engineHasQueue, replyTask != nil { return }
        postTask = Task { [weak self] in
            guard let self else { return }
            if !engineHasQueue, !(await self.unfinishedLegacyRunsAllow(post)) {
                self.postTask = nil
                return
            }
            await self.postMessage(post, queueSupported: engineHasQueue)
            self.postTask = nil
            self.flushPendingPosts()
        }
    }

    private func unfinishedLegacyRunsAllow(_ post: PendingChatSend) async -> Bool {
        guard let unfinished = try? await client.listActiveRuns() else { return false }
        return !unfinished.contains { $0.conversationID == post.conversationID }
    }

    private func postMessage(_ post: PendingChatSend, queueSupported: Bool) async {
        guard acceptsPosts, isForegroundActive, !isReadOnly else { return }
        var attempt = post
        // Mark before sending. Only servers that honor the stable ID are
        // safe to replay after the POST's outcome became ambiguous.
        attempt.phase = queueSupported ? .postedWithID : .review
        do {
            try pendingStore?.save(attempt)
        } catch {
            deferPendingForReview(post)
            return
        }
        updatePending(attempt)
        let accepted: CreatedRun
        do {
            if queueSupported {
                accepted = try await client.sendQueuedMessage(
                    conversationID: post.conversationID, text: post.text, messageID: post.id
                )
            } else {
                accepted = try await client.sendMessage(conversationID: post.conversationID, text: post.text)
            }
        } catch {
            await postFailed(post, attempt: attempt, error: error)
            return
        }
        acknowledgePending(post.id)
        guard conversationID == post.conversationID else { return }
        spokenRuns[accepted.runID] = post.spokenLanguage
        if let index = transcript.messages.firstIndex(where: { $0.id == post.id }) {
            transcript.messages[index].runID = accepted.runID
            transcript.messages[index].runState = accepted.runState ?? .running
        }
        if replyTask == nil, let state = accepted.runState, state != .running {
            // A different device may own the current reply, or this may be
            // an already-finished submission whose earlier ACK was lost.
            do {
                try await reloadAcceptedQueue(in: post.conversationID)
            } catch {
                if chatLoadFailure(for: error) == .gone {
                    await leaveDeletedChat(id: post.conversationID)
                    return
                }
                if isConnectionError(error) {
                    await applyConnectionSignal(.unreachable, error: error, saveCache: true)
                }
            }
        }
        followQueuedReplies()
        writeCache()
    }

    /// A post maxd did not accept. Into a chat maxd no longer has, the
    /// owner's words go back to the composer and the chat is left as a
    /// deleted one, so no message waits for review in a chat that is gone.
    /// Otherwise the message waits for review and the draft offers it again.
    private func postFailed(_ post: PendingChatSend, attempt: PendingChatSend, error: any Error) async {
        if chatLoadFailure(for: error) == .gone {
            if conversationID == post.conversationID, draft.isEmpty {
                restoreDraft(post.text, dictated: post.dictated)
            }
            await leaveDeletedChat(id: post.conversationID)
            return
        }
        deferPendingForReview(attempt)
        if conversationID == post.conversationID, draft.isEmpty {
            restoreDraft(post.text, dictated: post.dictated)
            retryPost = post
        }
        if isConnectionError(error) || isEngineStopping(error) {
            await applyConnectionSignal(.unreachable, error: error, saveCache: false)
        }
    }

    private func acknowledgePending(_ id: UUID) {
        posts.removeAll { $0.id == id }
        do {
            try pendingStore?.acknowledge(id)
        } catch {
            chatCacheLogger.warning("Could not remove an acknowledged pending message")
        }
    }

    private func deferPendingForReview(_ post: PendingChatSend) {
        var held = post
        held.phase = .review
        do {
            try pendingStore?.save(held)
        } catch {
            chatCacheLogger.warning("Could not update a retained pending message")
        }
        updatePending(held)
        markPendingForReview(held)
    }

    private func markPendingForReview(_ post: PendingChatSend) {
        guard conversationID == post.conversationID,
              let index = transcript.messages.firstIndex(where: { $0.id == post.id })
        else { return }
        transcript.messages[index].runState = nil
        transcript.messages[index].failure = String(localized: "Check this message before resending.", bundle: .module)
        transcript.messages[index].needsSendReview = true
    }

    private func updatePending(_ post: PendingChatSend) {
        if let index = posts.firstIndex(where: { $0.id == post.id }) { posts[index] = post }
    }

    private func reloadAcceptedQueue(in id: String) async throws {
        let stored = try await client.messages(conversationID: id)
        guard conversationID == id, replyTask == nil else { return }
        transcript.messages = try stored.map(chatMessage(from:))
        restorePendingBubbles()
    }

    func detachReply() {
        replyGeneration = UUID()
        pendingReply = .empty
        replyTask?.cancel()
        replyTask = nil
    }

    func followQueuedReplies() {
        guard replyTask == nil, !isReadOnly, let id = conversationID,
            let owner = transcript.messages.first(where: {
                $0.role == .owner && $0.runID != nil
                    && ($0.runState == .running || $0.runState == .queued)
            }),
            let runID = owner.runID
        else { return }
        let generation = replyGeneration
        transcript = followingReply(for: owner.id, in: transcript)
        replyTask = Task { [weak self] in
            guard let self else { return }
            await self.followReply(runID, in: id, generation: generation)
            guard self.replyGeneration == generation else { return }
            self.replyTask = nil
            self.followQueuedReplies()
            self.flushPendingPosts()
        }
    }

    private func followReply(_ runID: String, in id: String, generation: UUID) async {
        speechBuffer = ""
        pendingReply = .empty
        let language = spokenRuns.removeValue(forKey: runID)
        var startedSpeech = false
        var completed = false
        do {
            for try await event in client.events(runID: runID) {
                guard conversationID == id, replyGeneration == generation else { return }
                if case .done = event { completed = true }
                receive(event)
                if let language {
                    if !startedSpeech {
                        startedSpeech = true
                        speaker.stop()
                    }
                    speak(event, language: language)
                }
            }
        } catch {
            guard conversationID == id, replyGeneration == generation, !Task.isCancelled else { return }
            publishPendingReply()
            if language != nil { stopSpeaking() }
            if isConnectionError(error) {
                // Let the version watch recover from stored state on reconnect.
                transcript = losingRunStream(transcript)
                await applyConnectionSignal(.unreachable, error: error, saveCache: true)
            } else {
                transcript = failingRun(with: ownerFacingErrorText(for: error), in: transcript)
                // A run maxd no longer has may have gone with its chat.
                if chatLoadFailure(for: error) == .gone,
                    await leaveChatIfGone(id: id, generation: generation)
                {
                    return
                }
            }
        }
        publishPendingReply()
        writeCache()
        if completed {
            await reloadFinishedReply(in: id, generation: generation)
        }
    }

    /// One read of the stored chat after a run's Done. The reply's cards are
    /// written with the stored message at the end of the run and no stream
    /// event carries them, so this refetch is what puts them under the reply
    /// without leaving the chat. A chat maxd no longer has is left as a
    /// deleted one. Any other failed read, or an engine that still has no
    /// message stored, keeps what the stream drew.
    private func reloadFinishedReply(in id: String, generation: UUID) async {
        let stored: [MessageOut]
        do {
            stored = try await client.messages(conversationID: id)
        } catch {
            guard conversationID == id, replyGeneration == generation else { return }
            if chatLoadFailure(for: error) == .gone {
                await leaveDeletedChat(id: id)
            }
            return
        }
        guard conversationID == id, replyGeneration == generation else { return }
        guard let messages = try? stored.map(chatMessage(from:)), !messages.isEmpty else { return }
        transcript.messages = messages
        restorePendingBubbles()
        writeCache()
    }

    /// Folds one run event into the transcript. The transcript is assigned
    /// only when the fold changed it, so a delta for the hidden reply
    /// segment re-renders nothing.
    func receive(_ event: RunEvent) {
        let step = streaming(
            event, at: .now, into: transcript, pending: pendingReply, locale: .current
        )
        pendingReply = step.pending
        if step.transcript != transcript {
            transcript = step.transcript
        }
    }

    /// Puts the held-back reply text into the transcript, for a stream that
    /// stopped without an event completing the segment.
    func publishPendingReply() {
        let published = publishingPendingReply(pendingReply, in: transcript)
        pendingReply = .empty
        if published != transcript {
            transcript = published
        }
    }
}


private func pendingSaveError() -> String {
    String(localized: "Max couldn’t save this message. Your draft is still here.", bundle: .module)
}

/// The transcript after the reply stream dropped with the engine: nothing
/// on screen says Max is still at work (no running flag, tool, host or
/// browser card), while the half-collected reply stays hidden and the
/// owner's message keeps its run, so the reload on reconnect puts the
/// stored outcome in their place.
func losingRunStream(_ transcript: ChatTranscript) -> ChatTranscript {
    var next = transcript
    next.isRunning = false
    next.activeToolName = nil
    next.browserUsedInRun = false
    next.browserHost = nil
    return next
}
