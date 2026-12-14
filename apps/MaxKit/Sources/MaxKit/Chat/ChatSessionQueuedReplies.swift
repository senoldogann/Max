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
        transcript = followingReply(for: owner.id, in: transcript)
        replyTask = Task { [weak self] in
            guard let self else { return }
            await self.followReply(runID, in: id, generation: generation)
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

    private func followReply(_ runID: String, in id: String, generation: UUID) async {
        speechBuffer = ""
        pendingReply = .empty
        let language = spokenRuns.removeValue(forKey: runID)
        var startedSpeech = false
        var completed = false
        var proposedSkill = false
        var reachedTerminal = false
        do {
            for try await event in client.events(runID: runID) {
                guard conversationID == id, replyGeneration == generation else { return }
                if case .done = event { completed = true }
                if case .toolCall(_, "skill_propose", _) = event { proposedSkill = true }
                if event.isTerminal { reachedTerminal = true }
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
                // A run maxd no longer has may have gone with its chat: any
                // 404 here asks the chat's own load, which knows.
                if isNotFoundAnswer(error),
                    await leaveChatIfGone(id: id, generation: generation)
                {
                    return
                }
            }
        }
        publishPendingReply()
        writeCache()
        if completed || (supportsSkills && proposedSkill && reachedTerminal) {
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
        guard let messages = try? chatMessages(from: stored), !messages.isEmpty else { return }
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
