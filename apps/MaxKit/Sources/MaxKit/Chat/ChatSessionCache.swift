import Foundation

extension ChatSession {
    /// Saves the transcript for the next unreachable start. A cache that cannot be
    /// written does not break the chat: the next start simply has no cache.
    ///
    /// Only the snapshot is taken here, on the main actor. Mapping, encoding
    /// and the file write run off it in cache-file order, including during
    /// handover when both sessions still share the cache.
    func writeCache() {
        guard !isShutDown, let cacheStore, let conversationID else { return }
        let unaccepted = Set(posts.map(\.id)).union(retryPost.map { [$0.id] } ?? [])
        // The reply segment still being collected is hidden on screen, so
        // the cache never holds it either: a stream that drops mid-reply
        // must not leave the half-collected text behind as a finished
        // message for the next unreachable start. The reload on reconnect
        // puts the stored outcome in its place.
        let collecting = transcript.collectingReplyID
        let messages = transcript.messages.filter {
            !unaccepted.contains($0.id) && $0.id != collecting
        }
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

private func saveChatCache(_ cache: ChatCache, to store: ChatCacheStore) {
    do {
        try store.save(cache)
    } catch {
        chatCacheLogger.warning(
            "Couldn't write the chat cache: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
    }
}
