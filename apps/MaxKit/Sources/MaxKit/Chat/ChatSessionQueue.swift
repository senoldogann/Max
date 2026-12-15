import Foundation

extension ChatSession {
    func loadPendingPosts() async {
        guard !loadedPendingPosts else { return }
        guard let directory = cacheStore?.pendingDirectory else {
            loadedPendingPosts = true
            return
        }
        let scope = client.pendingChatScope()
        let legacyScope = await client.legacyPendingChatScope()
        guard !loadedPendingPosts else { return }
        do {
            try migrateLegacyPendingChatScope(root: directory, legacyScope: legacyScope, currentScope: scope)
        } catch {
            // The files not moved yet stay where they are; the next launch tries again.
            chatCacheLogger.warning(
                "legacy_journal_move_failed error=\(String(describing: error), privacy: .public) legacy_scope=\(legacyScope, privacy: .public) scope=\(scope, privacy: .public)"
            )
        }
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
        let parsed = SkillSlashDraft(draft)
        if editingMessageID != nil {
            guard !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                  canCompose, !isReadOnly, !isDiscarded else { return }
            // The edit route exists on engines without the slash envelope.
            // Unlike Send as text, it cannot fail closed when maxd rolls back.
            guard !parsed.isSlashLeading else {
                transcript.failure = String(localized: "Send slash-leading text as a new message.", table: "Chat", bundle: .module)
                return
            }
            await sendEdit(spoken: spoken, language: language)
            return
        }
        guard !parsed.isSlashLeading else {
            skillIssue = .unavailable
            return
        }
        await queueDraft(spoken: spoken, language: language, slash: nil, replaceReviewed: false)
    }

    func queueDraft(
        spoken: Bool, language: String, slash: PendingSlashSend?, replaceReviewed: Bool = true
    ) async {
        let captured = draft
        let text = slash == nil ? captured.trimmingCharacters(in: .whitespacesAndNewlines) : captured
        let scope = skillScope
        let selection = selectionGeneration
        guard editingMessageID == nil, !text.isEmpty, canCompose, !isDiscarded,
              slash == nil || !isReadOnly else { return }
        let location = await turnLocationForSend(slash: slash)
        let conversationID: String
        do {
            guard let ensured = try await ensureConversationID(), !isDiscarded else { return }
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
        // A session the root replaced meanwhile sends nothing: the text is
        // still in the draft it handed over.
        guard !isDiscarded, self.conversationID == conversationID,
              draft == captured, canCompose, editingMessageID == nil,
              slash == nil || (!isReadOnly && scope == skillScope && selection == selectionGeneration && supportsSkills)
        else { return }
        guard loadedPendingPosts, slash == nil || pendingStore != nil else {
            transcript.failure = pendingSaveError()
            return
        }
        let retry = retryPost.flatMap {
            $0.conversationID == conversationID && (replaceReviewed || $0.slash == nil) ? $0 : nil
        }
        let target = sendingReplyTarget(conversationID: conversationID, slash: slash)
        let post = pendingPost(
            conversationID: conversationID, text: text, slash: slash, target: target,
            retry: retry, spokenLanguage: spoken ? language : nil, location: location
        )
        do {
            try pendingStore?.save(post)
        } catch {
            transcript.failure = pendingSaveError()
            return
        }
        // The recovered text this draft held now lives in the new post.
        acknowledgeRecoveredDraft()
        if let retry {
            if retry.id != post.id { acknowledgePending(retry.id) }
            posts.removeAll { $0.id == retry.id }
            transcript.messages.removeAll { $0.id == retry.id }
            retryPost = nil
        }
        restoreDraft("", dictated: false)
        if target != nil, replyTarget == target { replyTarget = nil }
        transcript = queuingOwnerMessage(
            id: post.id, text: text, at: post.date, location: post.location, in: transcript,
            quote: target?.quote
        )
        posts.append(post)
        flushPendingPosts()
    }

    /// The chip's card when this send carries it: a skill run replies to
    /// nothing, and a target from another chat never rides along.
    private func sendingReplyTarget(conversationID: String, slash: PendingSlashSend?) -> ChatReplyTarget? {
        guard slash == nil, replyToField(target: replyTarget, conversationID: conversationID) != nil
        else { return nil }
        return replyTarget
    }

    /// The journal entry for a send. A resend of the reviewed entry with the
    /// same text, skill and target keeps its id, so the engine's idempotent
    /// route answers with the original run.
    private func pendingPost(
        conversationID: String, text: String, slash: PendingSlashSend?, target: ChatReplyTarget?,
        retry: PendingChatSend?, spokenLanguage: String?, location: TurnLocation?
    ) -> PendingChatSend {
        let repeats = retry?.repeats(
            conversationID: conversationID, text: text, slash: slash, replyTo: target?.reply
        ) == true
        return PendingChatSend(
            id: repeats ? (retry?.id ?? UUID()) : UUID(),
            conversationID: conversationID, text: text,
            date: retry?.date ?? orderedJournalDate(now: .now, after: posts.map(\.date).max()),
            spokenLanguage: spokenLanguage, dictated: draftIsDictated, slash: slash,
            replyTarget: target, location: location
        )
    }

    func restorePendingBubbles() {
        for post in posts where post.conversationID == conversationID && !isRecovered(post, held: heldRecoveredIDs) {
            if transcript.messages.contains(where: { $0.id == post.id && $0.runID != nil }) {
                acknowledgePending(post.id)
                continue
            }
            if !transcript.messages.contains(where: { $0.id == post.id }) {
                transcript = queuingOwnerMessage(
                    id: post.id, text: post.text, at: post.date, location: post.location,
                    in: transcript, quote: post.replyTarget?.quote
                )
            }
            if post.phase == .review || (post.slash != nil ? engineHasSkills == false
                : post.phase == .postedWithID && engineHasQueue == false) {
                markPendingForReview(post)
            }
        }
        restoreNotificationReplyBubbles()
    }

    /// Drops the deleted chat's unaccepted sends, journal included, so the
    /// queue never posts into a conversation maxd no longer has. Text
    /// already recovered into the composer stays until the owner is done.
    func dropPendingPosts(conversationID id: String) {
        for post in posts where post.conversationID == id && !isRecovered(post, held: heldRecoveredIDs) {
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
        // The same target goes back on the chip, so a resend keeps its id.
        if let target = post.replyTarget { replyTarget = target }
        retryPost = post
        if let issue = post.skillIssue { skillIssue = issue }
        if post.slash != nil { invalidateSkillCatalog() }
    }

    func flushPendingPosts() {
        guard postTask == nil, !isReadOnly, acceptsPosts, isForegroundActive,
              let engineHasQueue
        else { return }
        holdUnsupportedSlashPosts()
        guard let post = posts.first(where: {
            pendingChatRoute($0, held: heldRecoveredIDs, queueSupported: engineHasQueue, skillsSupported: engineHasSkills) != nil
        }), let route = pendingChatRoute(
            post, held: heldRecoveredIDs, queueSupported: engineHasQueue, skillsSupported: engineHasSkills
        )
        else { return }
        if route == .legacy, replyTask != nil { return }
        postTask = Task { [weak self] in
            guard let self else { return }
            if route == .legacy, !(await self.unfinishedLegacyRunsAllow(post)) {
                self.postTask = nil
                return
            }
            await self.postMessage(post)
            self.postTask = nil
            self.flushPendingPosts()
        }
    }

    private func holdUnsupportedSlashPosts() {
        let unsupported = posts.filter {
            guard $0.phase != .review, !isRecovered($0, held: heldRecoveredIDs) else { return false }
            if $0.slash != nil { return engineHasSkills == false }
            return SkillSlashDraft($0.text).isSlashLeading
        }
        for post in unsupported { deferPendingForReview(post, skillIssue: .unavailable) }
    }

    private func unfinishedLegacyRunsAllow(_ post: PendingChatSend) async -> Bool {
        let unfinished: [ActiveRun]
        do {
            unfinished = try await client.listActiveRuns()
        } catch {
            // A failed check blocks the post: without the active runs the
            // send cannot know the legacy run is finished, so the message
            // stays queued. The failure is logged, never swallowed.
            chatCacheLogger.warning(
                "Could not list active runs before a legacy post: \(String(describing: error), privacy: .public)"
            )
            return false
        }
        return !unfinished.contains { $0.conversationID == post.conversationID }
    }

    /// Posts the entry the flush picked, as the live queue holds it when
    /// this runs: the flush's copy decides nothing. An entry the owner sent
    /// or cleared on a replaced session, or one recovered or handed over
    /// since the flush, is neither saved nor posted; the flush after this
    /// picks the next one.
    private func postMessage(_ picked: PendingChatSend) async {
        let ticket = continuingTicket(for: picked.conversationID)
        guard acceptsPosts, isForegroundActive, !isReadOnly,
              let post = posts.first(where: { $0.id == picked.id }),
              let engineHasQueue,
              let route = pendingChatRoute(
                post, held: heldRecoveredIDs, queueSupported: engineHasQueue, skillsSupported: engineHasSkills
              )
        else { return }
        var attempt = post
        // Mark before sending. Only servers that honor the stable ID are
        // safe to replay after the POST's outcome became ambiguous.
        attempt.phase = route == .legacy ? .review : .postedWithID
        do {
            try pendingStore?.save(attempt)
        } catch {
            deferPendingForReview(post)
            return
        }
        updatePending(attempt)
        let accepted: CreatedRun
        do {
            accepted = try await dispatch(post, route: route)
        } catch {
            await postFailed(post, error: error)
            return
        }
        acknowledgePending(post.id)
        // A discarded session leaves the screen and the shared cache to
        // the live one, and so does a newer selection: the ticket is the
        // one staleness rule, here as for a load.
        guard applies(ticket) else { return }
        spokenRuns[accepted.runID] = post.spokenLanguage
        if let index = transcript.messages.firstIndex(where: { $0.id == post.id }) {
            transcript.messages[index].runID = accepted.runID
            transcript.messages[index].runState = accepted.runState ?? .running
        }
        if replyTask == nil, let state = accepted.runState, state != .running {
            // A different device may own the current reply, or this may be
            // an already-finished submission whose earlier ACK was lost.
            do {
                try await reloadAcceptedQueue(in: post.conversationID, ticket: ticket)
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

    private func dispatch(_ post: PendingChatSend, route: PendingChatRoute) async throws -> CreatedRun {
        switch route {
        case .skill(let invocation):
            try await client.invokeSkill(
                conversationID: post.conversationID, messageID: post.id, skillID: invocation.skillID,
                revision: invocation.revision, text: invocation.arguments
            )
        case .literal:
            try await client.sendLiteralSkillText(conversationID: post.conversationID, messageID: post.id, text: post.text)
        case .queued:
            let replyTo = replyToField(
                target: post.replyTarget, conversationID: post.conversationID
            )
            // A located send takes its own guarded route (task 460).
            // An engine that no longer lists the feature gets the plain
            // send: the message is never stranded for its location.
            if let location = post.location, let engine = engineInfo,
               engine.supports(.turnLocation) {
                try await client.sendLocatedMessage(
                    conversationID: post.conversationID, text: post.text, messageID: post.id,
                    location: location, replyTo: replyTo, engine: engine
                )
            } else {
                try await client.sendQueuedMessage(
                    conversationID: post.conversationID, text: post.text, messageID: post.id,
                    replyTo: replyTo
                )
            }
        case .legacy:
            try await client.sendMessage(
                conversationID: post.conversationID, text: post.text,
                replyTo: replyToField(target: post.replyTarget, conversationID: post.conversationID)
            )
        }
    }

    func acknowledgePending(_ id: UUID) {
        posts.removeAll { $0.id == id }
        do {
            try pendingStore?.acknowledge(id)
        } catch {
            chatCacheLogger.warning("Could not remove an acknowledged pending message")
        }
    }

    func deferPendingForReview(_ post: PendingChatSend, skillIssue: SkillDraftIssue? = nil) {
        var held = post
        held.phase = .review
        held.skillIssue = skillIssue ?? held.skillIssue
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
        transcript.messages[index].failure = post.skillIssue?.ownerText
            ?? String(localized: "Check this message before resending.", table: "Chat", bundle: .module)
        transcript.messages[index].needsSendReview = true
    }

    func updatePending(_ post: PendingChatSend) {
        if let index = posts.firstIndex(where: { $0.id == post.id }) { posts[index] = post }
    }

    private func reloadAcceptedQueue(in id: String, ticket: ChatLoadTicket) async throws {
        // The same in-flight race as the Done refetch: a message accepted
        // while this fetch runs is not in the stored list yet, and a card
        // anchored under a streamed segment must not lose its message.
        let shownBeforeFetch = Set(transcript.messages.map(\.id))
        let pendingBeforeFetch = Set(posts.map(\.id))
        let stored = try await client.messages(conversationID: id)
        guard applies(ticket), replyTask == nil else { return }
        transcript = mergingRefetchedMessages(
            try chatMessages(from: stored), into: transcript,
            shownBeforeFetch: shownBeforeFetch, pendingBeforeFetch: pendingBeforeFetch,
            pendingNow: Set(posts.map(\.id))
        )
        restorePendingBubbles()
    }
}

/// Whether the queue may post this entry now: its phase posts on this
/// engine, and it is not recovered text the session holds.
func mayPostNow(_ post: PendingChatSend, held: Set<UUID>, queueSupported: Bool) -> Bool {
    post.phase.mayPost(queueSupported: queueSupported) && !isRecovered(post, held: held)
}

private func pendingSaveError() -> String {
    String(localized: "Max couldn’t save this message. Your draft is still here.", table: "Chat", bundle: .module)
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
    next.desktopUsedInRun = false
    next.lastLiveKind = nil
    return next
}
