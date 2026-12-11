import Foundation

struct PendingChatSend {
    let id: UUID
    let conversationID: String
    let text: String
    let date: Date
    let spokenLanguage: String?
    let dictated: Bool
}

extension ChatSession {
    /// Accept another message while a reply is active without resetting that reply.
    public func send(spoken: Bool, language: String) async {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isReadOnly, let conversationID else { return }
        let retry = retryPost
        let post = PendingChatSend(
            id: retry?.text == text && retry?.conversationID == conversationID
                ? (retry?.id ?? UUID()) : UUID(),
            conversationID: conversationID, text: text, date: .now,
            spokenLanguage: spoken ? language : nil, dictated: draftIsDictated
        )
        retryPost = nil
        restoreDraft("", dictated: false)
        transcript = queuingOwnerMessage(id: post.id, text: text, at: post.date, in: transcript)
        posts.append(post)
        flushPendingPosts()
    }

    func restorePendingBubbles() {
        for post in posts where post.conversationID == conversationID {
            guard !transcript.messages.contains(where: { $0.id == post.id }) else { continue }
            transcript = queuingOwnerMessage(id: post.id, text: post.text, at: post.date, in: transcript)
        }
    }

    func flushPendingPosts() {
        guard postTask == nil, !isReadOnly, let post = posts.first else { return }
        // Until an API 2 daemon advertises its queue, don't send it concurrent
        // writes. Local waiting bubbles still clear the composer immediately.
        if engineHasQueue != true, replyTask != nil { return }
        postTask = Task { [weak self] in
            guard let self else { return }
            await self.postMessage(post)
            self.postTask = nil
            self.flushPendingPosts()
        }
    }

    private func postMessage(_ post: PendingChatSend) async {
        do {
            let accepted = try await client.sendMessage(
                conversationID: post.conversationID, text: post.text, messageID: post.id
            )
            posts.removeAll { $0.id == post.id }
            engineHasQueue = accepted.runState != nil
            guard conversationID == post.conversationID else { return }
            spokenRuns[accepted.runID] = post.spokenLanguage
            if let index = transcript.messages.firstIndex(where: { $0.id == post.id }) {
                transcript.messages[index].runID = accepted.runID
                transcript.messages[index].runState = accepted.runState ?? .running
            }
            if replyTask == nil, accepted.runState == .queued {
                // A different device may already own the current reply.
                try await reloadAcceptedQueue(in: post.conversationID)
            } else if accepted.runState == .done || accepted.runState == .error {
                // An idempotent retry may find an already-finished reply.
                if replyTask == nil { try await reloadAcceptedQueue(in: post.conversationID) }
            }
            followQueuedReplies()
            writeCache()
        } catch {
            if posts.contains(where: { $0.id == post.id }) {
                posts.removeAll { $0.id == post.id }
                retryPost = post
                if conversationID == post.conversationID {
                    transcript.messages.removeAll { $0.id == post.id }
                    if draft.isEmpty {
                        restoreDraft(post.text, dictated: post.dictated)
                    } else {
                        var unsent = ChatMessage(
                            id: post.id, role: .owner, text: post.text, date: post.date,
                            failure: error.localizedDescription
                        )
                        unsent.runState = .error
                        transcript.messages.append(unsent)
                    }
                }
            }
            if isConnectionError(error) {
                await applyConnectionSignal(.unreachable, error: error, saveCache: false)
            } else if conversationID == post.conversationID {
                transcript.failure = error.localizedDescription
            }
        }
    }

    private func reloadAcceptedQueue(in id: String) async throws {
        let stored = try await client.messages(conversationID: id)
        guard conversationID == id, replyTask == nil else { return }
        transcript.messages = try stored.map(chatMessage(from:))
        restorePendingBubbles()
    }

    func detachReply() {
        replyGeneration = UUID()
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
        let language = spokenRuns.removeValue(forKey: runID)
        var startedSpeech = false
        do {
            for try await event in client.events(runID: runID) {
                guard conversationID == id, replyGeneration == generation else { return }
                transcript = applying(event, at: .now, to: transcript)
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
            if language != nil { stopSpeaking() }
            if isConnectionError(error) {
                // Let the version watch recover from stored state on reconnect.
                transcript.isRunning = false
                await applyConnectionSignal(.unreachable, error: error, saveCache: true)
            } else {
                transcript = failingRun(with: error.localizedDescription, in: transcript)
            }
        }
        writeCache()
    }
}
