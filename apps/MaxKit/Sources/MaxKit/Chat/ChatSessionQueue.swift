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

    /// Accept another message while a reply is active; a new chat's first send creates it.
    public func send(spoken: Bool, language: String) async {
        let parsed = SkillSlashDraft(draft)
        if editingMessageID != nil {
            // An edit carries no new files; chips hold it back.
            guard pendingAttachments.isEmpty else { return }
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
            // Attachments never ride a skill command; the chips stay put.
            if pendingAttachments.isEmpty { skillIssue = .unavailable }
            else { transcript.failure = attachmentsWithSkillText() }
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
        // Chips this send claims; a skill send claims none.
        let chips = slash == nil ? pendingAttachments : []
        if slash != nil, !pendingAttachments.isEmpty {
            transcript.failure = attachmentsWithSkillText()
            return
        }
        guard editingMessageID == nil, canCompose, !isDiscarded,
              slash == nil || !isReadOnly,
              composerDraftCanSend(text: text, attachments: chips)
        else { return }
        // Only the plain queued route carries a location; the attachment
        // route has no such field, so a send with files carries none.
        let location = chips.isEmpty ? await turnLocationForSend(slash: slash) : nil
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
        // A replaced session sends nothing; its draft handed over.
        guard !isDiscarded, self.conversationID == conversationID,
              draft == captured, canCompose, editingMessageID == nil,
              pendingAttachments == chips,
              slash == nil || (!isReadOnly && scope == skillScope && selection == selectionGeneration && supportsSkills)
        else { return }
        // Chips bound elsewhere leave together; the draft stays.
        if !chips.isEmpty, attachmentConversationID != conversationID {
            clearPendingAttachments()
            transcript.failure = attachmentFailureText()
            return
        }
        // Totals judged again at send: limits may have tightened.
        if let exceeded = attachmentTotalLimitExceeded(
            chips.map { (kind: $0.kind, byteSize: $0.byteSize) }, limits: currentAttachmentLimits
        ) {
            transcript.failure = AttachmentPreparationFailure.tooLarge(limitBytes: exceeded).ownerText
            return
        }
        // Like slash, attachment sends need the journal store.
        guard loadedPendingPosts, (slash == nil && chips.isEmpty) || pendingStore != nil else {
            transcript.failure = pendingSaveError()
            return
        }
        journalAndPublishDraft(
            conversationID: conversationID, text: text, slash: slash, chips: chips,
            replaceReviewed: replaceReviewed, spoken: spoken, language: language,
            location: location
        )
    }

    /// A one-shot card action's own send (task 720): a question choice or
    /// "Buy with Max" journals its own message, bound to `target`, and
    /// touches nothing the owner is composing. The draft, an edit in
    /// progress, a post under review, the reply chip and the attachment
    /// chips all stay exactly as they were, so a card can never revise
    /// the message being edited or claim an unrelated ready chip.
    func sendCardAction(text: String, target: ChatReplyTarget?) async {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, canCompose, !isReadOnly, !isDiscarded else { return }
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
        // The action belongs to the chat its card is in; another chat
        // opened while this waited never receives it.
        guard self.conversationID == conversationID,
              target == nil || target?.conversationID == conversationID
        else { return }
        await loadPendingPosts()
        guard !isDiscarded, self.conversationID == conversationID, canCompose else { return }
        guard loadedPendingPosts else {
            transcript.failure = pendingSaveError()
            return
        }
        let post = PendingChatSend(
            id: UUID(), conversationID: conversationID, text: text,
            date: orderedJournalDate(now: .now, after: posts.map(\.date).max()),
            spokenLanguage: nil, dictated: false, slash: nil, replyTarget: target
        )
        do {
            try pendingStore?.save(post)
        } catch {
            transcript.failure = pendingSaveError()
            return
        }
        transcript = queuingOwnerMessage(
            id: post.id, text: text, at: post.date, in: transcript, quote: target?.quote
        )
        posts.append(post)
        flushPendingPosts()
    }

    /// Journals the draft and chips, shows the bubble, flushes.
    /// A repeated reviewed entry keeps its id and attachments.
    private func journalAndPublishDraft(
        conversationID: String, text: String, slash: PendingSlashSend?,
        chips: [PendingAttachment], replaceReviewed: Bool,
        spoken: Bool, language: String, location: TurnLocation?
    ) {
        let journalAttachments = chips.isEmpty ? nil : chips.map(PendingChatAttachment.init)
        let retry = retryPost.flatMap {
            $0.conversationID == conversationID && (replaceReviewed || $0.slash == nil) ? $0 : nil
        }
        let target = sendingReplyTarget(
            conversationID: conversationID, slash: slash, hasAttachments: !chips.isEmpty
        )
        var post = pendingPost(
            conversationID: conversationID, text: text, slash: slash, target: target,
            attachments: journalAttachments, retry: retry, spokenLanguage: spoken ? language : nil,
            location: location
        )
        post.attachments = journalAttachments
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
        setBubbleAttachments(chips.map(ChatAttachment.init), messageID: post.id)
        // The journal entry claims the uploads now; chips leave without a delete.
        if !chips.isEmpty { clearPendingAttachments(deleteUploaded: false) }
        posts.append(post)
        flushPendingPosts()
    }

    /// The chip's card when this send carries it: a skill run replies to
    /// nothing, the attachment route has no `reply_to` field so a send with
    /// files leaves the chip in the composer, and a target from another chat
    /// never rides along.
    private func sendingReplyTarget(
        conversationID: String, slash: PendingSlashSend?, hasAttachments: Bool
    ) -> ChatReplyTarget? {
        guard slash == nil, !hasAttachments, replyToField(target: replyTarget, conversationID: conversationID) != nil
        else { return nil }
        return replyTarget
    }

    /// The journal entry for a send. A resend of the reviewed entry with the
    /// same text, skill, target and attachments keeps its id, so the engine's
    /// idempotent route answers with the original run.
    private func pendingPost(
        conversationID: String, text: String, slash: PendingSlashSend?, target: ChatReplyTarget?,
        attachments: [PendingChatAttachment]?, retry: PendingChatSend?, spokenLanguage: String?,
        location: TurnLocation?
    ) -> PendingChatSend {
        let repeats = retry?.repeats(
            conversationID: conversationID, text: text, slash: slash, replyTo: target?.reply,
            attachments: attachments
        ) == true
        var post = PendingChatSend(
            id: repeats ? (retry?.id ?? UUID()) : UUID(),
            conversationID: conversationID, text: text,
            date: retry?.date ?? orderedJournalDate(now: .now, after: posts.map(\.date).max()),
            spokenLanguage: spokenLanguage, dictated: draftIsDictated, slash: slash,
            replyTarget: target, location: location
        )
        post.attachments = attachments
        return post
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
                setBubbleAttachments(
                    (post.attachments ?? []).map(ChatAttachment.init), messageID: post.id
                )
            }
            if post.phase == .review
                || (post.hasAttachments && post.slash != nil)
                || (post.hasAttachments ? engineHasAttachments == false
                : post.slash != nil ? engineHasSkills == false
                : post.phase == .postedWithID && engineHasQueue == false) {
                markPendingForReview(post)
            }
        }
        restoreNotificationReplyBubbles()
    }

    /// Drops the deleted chat's unaccepted sends, journal included.
    /// Recovered composer text stays until the owner is done.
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
        // Newer chips present: it stays in review, files and all.
        guard !post.hasAttachments || pendingAttachments.isEmpty else { return }
        restoreReviewedPost(post)
    }

    /// Puts a post that waits for review back into the composer exactly
    /// as it was sent: text, reply target, attachment chips and skill
    /// issue. The target is the post's own, cleared when it had none, so
    /// a resend repeats the original request and keeps its id instead of
    /// minting a fresh one that could duplicate a run maxd already
    /// committed behind an answer the client could not read.
    func restoreReviewedPost(_ post: PendingChatSend) {
        restoreDraft(post.text, dictated: post.dictated)
        replyTarget = post.replyTarget
        retryPost = post
        restoreAttachmentChips(from: post)
        if let issue = post.skillIssue { skillIssue = issue }
        if post.slash != nil { invalidateSkillCatalog() }
    }

    func flushPendingPosts() {
        guard postTask == nil, !isReadOnly, acceptsPosts, isForegroundActive
        else { return }
        holdUnsupportedSlashPosts()
        holdUnsupportedAttachmentPosts()
        // Attachment posts flush without a queue answer.
        let picked = posts.lazy.compactMap { post in
            flushablePendingChatRoute(
                post, held: self.heldRecoveredIDs, queueSupported: self.engineHasQueue,
                skillsSupported: self.engineHasSkills, attachmentsSupported: self.engineHasAttachments
            ).map { (post, $0) }
        }.first
        guard let (post, route) = picked else { return }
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
            if $0.hasAttachments { return false }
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

    /// Posts the flush's pick as the live queue holds it now, or picks on if it moved.
    private func postMessage(_ picked: PendingChatSend) async {
        let ticket = continuingTicket(for: picked.conversationID)
        guard acceptsPosts, isForegroundActive, !isReadOnly,
              let post = posts.first(where: { $0.id == picked.id }),
              let route = flushablePendingChatRoute(
                post, held: self.heldRecoveredIDs, queueSupported: self.engineHasQueue,
                skillsSupported: self.engineHasSkills, attachmentsSupported: self.engineHasAttachments
              )
        else { return }
        var attempt = post
        // Mark before sending: only stable-id servers replay safely.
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
        var needsReload = false
        if let index = transcript.messages.firstIndex(where: { $0.id == post.id }) {
            transcript.messages[index].runID = accepted.runID
            transcript.messages[index].runState = accepted.runState ?? .running
        } else {
            // The bubble is gone: `finish(replacing:)` removed it as an
            // entry the replaced session recovered and then sent or
            // cleared. maxd accepted this post anyway, so the chat's
            // stored messages are the one place it shows again with its
            // run; without it the accepted message is off the screen and
            // nothing follows its reply.
            needsReload = true
        }
        if replyTask == nil, needsReload || (accepted.runState.map { $0 != .running } ?? false) {
            // Another device may own the reply, or its ACK was lost.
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
            return try await client.invokeSkill(
                conversationID: post.conversationID, messageID: post.id, skillID: invocation.skillID,
                revision: invocation.revision, text: invocation.arguments
            )
        case .literal:
            return try await client.sendLiteralSkillText(
                conversationID: post.conversationID, messageID: post.id, text: post.text
            )
        case .queued:
            return try await dispatchQueued(post)
        case .legacy:
            return try await client.sendMessage(
                conversationID: post.conversationID, text: post.text,
                replyTo: replyToField(target: post.replyTarget, conversationID: post.conversationID)
            )
        case .attachments:
            return try await client.sendMessage(
                conversationID: post.conversationID, text: post.text,
                attachmentIDs: (post.attachments ?? []).map(\.id), messageID: post.id
            )
        }
    }

    private func dispatchQueued(_ post: PendingChatSend) async throws -> CreatedRun {
        let replyTo = replyToField(target: post.replyTarget, conversationID: post.conversationID)
        // A located send takes its own guarded route (task 460).
        // An engine that no longer lists the feature gets the plain
        // send: the message is never stranded for its location.
        if let location = post.location, let engine = engineInfo,
           engine.supports(.turnLocation) {
            return try await client.sendLocatedMessage(
                conversationID: post.conversationID, text: post.text, messageID: post.id,
                location: location, replyTo: replyTo, engine: engine
            )
        }
        return try await client.sendQueuedMessage(
            conversationID: post.conversationID, text: post.text, messageID: post.id,
            replyTo: replyTo
        )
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

/// Whether the queue may post this entry now.
func mayPostNow(_ post: PendingChatSend, held: Set<UUID>, queueSupported: Bool) -> Bool {
    post.phase.mayPost(queueSupported: queueSupported) && !isRecovered(post, held: held)
}

private func pendingSaveError() -> String {
    String(localized: "Max couldn’t save this message. Your draft is still here.", table: "Chat", bundle: .module)
}

/// The transcript after the reply stream dropped with the engine.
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
