import Foundation

extension ChatSession {
    func detachReply() {
        replyGeneration = UUID()
        pendingReply = .empty
        replyTask?.cancel()
        replyTask = nil
    }

    func followQueuedReplies() {
        guard replyTask == nil, !isReadOnly, !isDiscarded, let id = conversationID,
            let owner = transcript.messages.first(where: {
                $0.role == .owner && $0.runID != nil
                    && ($0.runState?.isUnfinished ?? false)
            }),
            let runID = owner.runID
        else { return }
        let generation = replyGeneration
        let ticket = continuingTicket(for: id)
        transcript = followingReply(for: owner.id, in: transcript)
        replyTask = Task { [weak self] in
            guard let self else { return }
            await self.followReply(runID, in: id, generation: generation, ticket: ticket)
            guard self.replyGeneration == generation else { return }
            self.replyTask = nil
            self.followQueuedReplies()
            if self.replyTask == nil {
                // No change poll runs while a reply streams: catch up on
                // what the other device did meanwhile. A next stream
                // defers this to its own end.
                await self.catchUpAfterStream(id: id)
            }
            self.flushPendingPosts()
        }
    }

    private func followReply(
        _ runID: String, in id: String, generation: UUID, ticket: ChatLoadTicket
    ) async {
        speechBuffer = ""
        pendingReply = .empty
        let language = spokenRuns.removeValue(forKey: runID)
        if language != nil {
            speakingRunID = runID
        }
        defer {
            if speakingRunID == runID {
                speakingRunID = nil
            }
        }
        var startedSpeech = false
        var completed = false
        var proposedSkill = false
        var reachedTerminal = false
        do {
            for try await event in client.events(runID: runID) {
                guard applies(ticket), replyGeneration == generation else { return }
                if case .done = event { completed = true }
                if case .toolCall(_, "skill_propose", _) = event { proposedSkill = true }
                if event.isTerminal { reachedTerminal = true }
                receive(event)
                if let language {
                    if !startedSpeech {
                        startedSpeech = true
                        speaker.stop()
                    }
                    speak(event, language: language, runID: runID)
                }
            }
        } catch {
            guard applies(ticket), replyGeneration == generation, !Task.isCancelled else { return }
            if language != nil { stopSpeaking() }
            if isConnectionError(error) {
                revealInterruptedReply()
                // Let the version watch recover from stored state on reconnect.
                transcript = losingRunStream(transcript)
                await applyConnectionSignal(.unreachable, error: error, saveCache: true)
            } else {
                publishPendingReply()
                transcript = failingRun(with: ownerFacingErrorText(for: error), in: transcript)
                // A run maxd no longer has may have gone with its chat: any
                // 404 here asks the chat's own load, which knows.
                if isNotFoundAnswer(error),
                    await leaveChatIfGone(id: id, generation: generation, ticket: ticket)
                {
                    return
                }
            }
        }
        publishPendingReply()
        writeCache()
        if completed || (supportsSkills && proposedSkill && reachedTerminal) {
            await reloadFinishedReply(in: id, generation: generation, ticket: ticket)
        }
    }

    /// One read of the stored chat after a run's Done. The reply's cards are
    /// written with the stored message at the end of the run and no stream
    /// event carries them, so this refetch is what puts them under the reply
    /// without leaving the chat. A chat maxd no longer has is left as a
    /// deleted one. Any other failed read, or an engine that still has no
    /// message stored, keeps what the stream drew.
    private func reloadFinishedReply(
        in id: String, generation: UUID, ticket: ChatLoadTicket
    ) async {
        // What the screen and the queue held when the fetch started, so
        // the merge can tell a message accepted while it was in flight
        // from one the stored chat simply replaces.
        let shownBeforeFetch = Set(transcript.messages.map(\.id))
        let pendingBeforeFetch = Set(posts.map(\.id))
        let stored: [MessageOut]
        do {
            stored = try await client.messages(conversationID: id)
        } catch {
            guard applies(ticket), replyGeneration == generation else { return }
            if chatLoadFailure(for: error) == .gone {
                await leaveDeletedChat(id: id)
            }
            return
        }
        guard applies(ticket), replyGeneration == generation else { return }
        guard let messages = try? chatMessages(from: stored), !messages.isEmpty else { return }
        transcript = mergingRefetchedMessages(
            messages, into: transcript, shownBeforeFetch: shownBeforeFetch,
            pendingBeforeFetch: pendingBeforeFetch, pendingNow: Set(posts.map(\.id))
        )
        restorePendingBubbles()
        writeCache()
    }

    /// Folds one run event into the transcript. The transcript is assigned
    /// only when the fold changed it, so a delta for the hidden reply
    /// segment re-renders nothing.
    func receive(_ event: RunEvent) {
        if case .done = event { haptic(.replyFinished) }
        let step = streaming(
            event, at: .now, into: transcript, pending: pendingReply, locale: .current
        )
        pendingReply = step.pending
        if step.transcript != transcript {
            transcript = step.transcript
        }
    }

    /// Keep a partial answer readable after a connection loss without
    /// completing its segment or reintroducing discarded narration.
    func revealInterruptedReply() {
        var visible = publishingPendingReply(pendingReply, in: transcript)
        pendingReply = .empty
        visible.interruptedReplyID = visible.collectingReplyID
        if visible != transcript { transcript = visible }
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

/// The transcript after a refetch of the stored chat replaces the streamed
/// copy at the end of a reply.
///
/// The stored messages win, with two exceptions the fetch cannot know
/// about. A message that appeared on screen while the fetch was in flight,
/// and a queued message maxd accepted during it (pending when the fetch
/// started, gone from the queue now), are kept after the stored messages:
/// the stored list was read before maxd took them, so replacing outright
/// would drop a message the owner already sent. A message still pending
/// is not kept here; `restorePendingBubbles()` puts its bubble back.
///
/// Approval, secret and recovery cards keep their place by re-anchoring:
/// a card anchored under a streamed reply segment, whose local id the
/// stored reply does not carry, moves under that stored reply instead of
/// pointing at a message that no longer exists, which would hide it.
func mergingRefetchedMessages(
    _ stored: [ChatMessage],
    into transcript: ChatTranscript,
    shownBeforeFetch: Set<UUID>,
    pendingBeforeFetch: Set<UUID>,
    pendingNow: Set<UUID>
) -> ChatTranscript {
    var next = transcript
    let storedIDs = Set(stored.map(\.id))
    let kept = transcript.messages.filter { message in
        guard !storedIDs.contains(message.id) else { return false }
        if !shownBeforeFetch.contains(message.id) { return true }
        return pendingBeforeFetch.contains(message.id) && !pendingNow.contains(message.id)
    }
    next.messages = stored + kept
    let mergedIDs = Set(next.messages.map(\.id))
    next.approvals = transcript.approvals.map { approval in
        var approval = approval
        approval.afterMessageID = reanchoredCardAnchor(
            approval.afterMessageID, local: transcript.messages, merged: next.messages
        )
        return approval
    }
    next.secretRequests = transcript.secretRequests.map { request in
        var request = request
        request.afterMessageID = reanchoredCardAnchor(
            request.afterMessageID, local: transcript.messages, merged: next.messages
        )
        return request
    }
    next.helpRequests = transcript.helpRequests.map { request in
        var request = request
        request.afterMessageID = reanchoredCardAnchor(
            request.afterMessageID, local: transcript.messages, merged: next.messages
        )
        return request
    }
    next.recoverySteps = transcript.recoverySteps.map { step in
        ChatRecoveryStep(
            callID: step.callID, channel: step.channel, failed: step.failed,
            afterMessageID: reanchoredCardAnchor(
                step.afterMessageID, local: transcript.messages, merged: next.messages
            ) ?? step.afterMessageID
        )
    }
    // Reply bookkeeping that named a streamed segment the stored copy
    // replaced names nothing now.
    if let id = next.collectingReplyID, !mergedIDs.contains(id) {
        next.collectingReplyID = nil
    }
    if let id = next.completedReplyID, !mergedIDs.contains(id) {
        next.completedReplyID = nil
    }
    if let id = next.runOwnerMessageID, !mergedIDs.contains(id) {
        next.runOwnerMessageID = nil
    }
    return next
}

/// Where a card anchored under `anchor` sits after the merge: the same
/// message when it survived, else the stored reply that follows the
/// nearest preceding message that survived (the reply whose streamed
/// segment the card was under), else that preceding message itself. Nil
/// when nothing before the card survived, which puts the card at the top
/// of the transcript rather than hiding it.
private func reanchoredCardAnchor(
    _ anchor: UUID?, local: [ChatMessage], merged: [ChatMessage]
) -> UUID? {
    guard let anchor else { return nil }
    if merged.contains(where: { $0.id == anchor }) { return anchor }
    guard let index = local.firstIndex(where: { $0.id == anchor }) else { return nil }
    for preceding in local[..<index].reversed() {
        guard let mergedIndex = merged.firstIndex(where: { $0.id == preceding.id }) else {
            continue
        }
        if let reply = merged[(mergedIndex + 1)...].first(where: { $0.role == .assistant }) {
            return reply.id
        }
        return preceding.id
    }
    return nil
}
