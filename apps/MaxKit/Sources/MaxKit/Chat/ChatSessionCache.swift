import Foundation

extension ChatSession {
    /// Local sends are absent from stored history until acknowledged.
    /// Ignore them both in the offline cache and when comparing a reload.
    var unacceptedMessageIDs: Set<UUID> {
        Set(posts.map(\.id)).union(retryPost.map { [$0.id] } ?? [])
            .union(shownNotificationReplyIDs)
    }

    /// Saves the transcript for the next unreachable start. A cache that cannot be
    /// written does not break the chat: the next start simply has no cache.
    ///
    /// Only the snapshot is taken here, on the main actor. Mapping, encoding
    /// and the file write run off it in cache-file order, including during
    /// handover when both sessions still share the cache.
    func writeCache() {
        guard !isShutDown, let cacheStore, let conversationID else { return }
        let messages = messagesForCache(transcript, unaccepted: unacceptedMessageIDs)
        let savedAt = Date.now
        let scope = client.pendingChatScope()
        cacheWrite = cacheStore.enqueueMutation {
            saveChatCache(
                chatCache(of: messages, scope: scope, conversationID: conversationID, savedAt: savedAt),
                to: cacheStore
            )
        }
    }

    /// Stops everything this session runs and waits for its last cache
    /// write, so a caller that forgets the pairing can delete the cache and
    /// the pending journal after it without a late write bringing them back.
    public func shutDown() async {
        lifecycle = .shutDown
        stopWatching()
        clearPictureCache()
        postTask?.cancel()
        await postTask?.value
        await cacheWrite?.value
    }
}

extension ChatSession {
    /// Drops the deleted chat from the cache, so the next unreachable start
    /// never paints it. Only a cache holding that chat goes; another
    /// chat's cache stays. The removal follows earlier writes and precedes
    /// later writes to the same cache, even from a replacement session.
    func forgetCachedConversation(id: String) {
        guard let cacheStore else { return }
        cacheWrite = cacheStore.enqueueMutation {
            removeCachedConversation(id: id, from: cacheStore)
        }
    }
}

private func removeCachedConversation(id: String, from store: ChatCacheStore) {
    do {
        if try store.load()?.conversationID == id {
            try store.remove()
        }
    } catch {
        chatCacheLogger.warning(
            "Couldn't remove the deleted chat from the cache: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
    }
}

/// The messages one cache write holds: the transcript without the sends
/// maxd has not accepted yet, and without the reply of a run that has not
/// finished. A half-streamed reply cached as it stands would paint as a
/// finished one on a cold start with maxd unreachable (task 356); the
/// owner's message stays, with its run, so the reload on reconnect puts
/// the stored outcome in its place. The reply's segments are the
/// assistant messages between the run's owner message and the next owner
/// message: a queued send behind it keeps its place, and a reply that
/// finished (its owner message no longer unfinished) caches whole.
func messagesForCache(_ transcript: ChatTranscript, unaccepted: Set<UUID>) -> [ChatMessage] {
    // A disconnected screen can reveal its partial reply, but the
    // collecting segment never caches, even without a run owner named.
    let collecting = transcript.collectingReplyID
    let messages = transcript.messages.filter { !unaccepted.contains($0.id) && $0.id != collecting }
    guard let ownerID = transcript.runOwnerMessageID,
        let ownerIndex = messages.firstIndex(where: { $0.id == ownerID }),
        transcript.isRunning || (messages[ownerIndex].runState?.isUnfinished ?? false)
    else { return messages }
    let replyEnd = messages[(ownerIndex + 1)...].firstIndex(where: { $0.role == .owner })
        ?? messages.endIndex
    return messages.enumerated().filter { index, message in
        !(index > ownerIndex && index < replyEnd && message.role == .assistant)
    }.map(\.element)
}

/// The cache for these messages of one conversation, written by the pairing `scope`.
func chatCache(
    of messages: [ChatMessage], scope: String, conversationID: String, savedAt: Date
) -> ChatCache {
    ChatCache(
        version: ChatCache.currentVersion,
        scope: scope,
        conversationID: conversationID,
        messages: messages.map { messageOut(from: $0, conversationID: conversationID) },
        savedAt: savedAt
    )
}

// Internal: the background refresh writes through the same save.
func saveChatCache(_ cache: ChatCache, to store: ChatCacheStore) {
    do {
        try store.save(cache)
    } catch {
        chatCacheLogger.warning(
            "Couldn't write the chat cache: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
    }
}
