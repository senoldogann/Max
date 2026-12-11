import Foundation

extension ChatSession {
    /// Saves the transcript for the next unreachable start. A cache that cannot be
    /// written does not break the chat: the next start simply has no cache.
    ///
    /// Only the snapshot is taken here, on the main actor. Mapping, encoding
    /// and the file write run off it, each write after the one before, so the
    /// newest transcript is the one left on disk.
    func writeCache() {
        guard !isShutDown, let cacheStore, let conversationID else { return }
        let unaccepted = Set(posts.map(\.id)).union(retryPost.map { [$0.id] } ?? [])
        let messages = transcript.messages.filter { !unaccepted.contains($0.id) }
        let savedAt = Date.now
        let scope = client.pendingChatScope()
        let previous = cacheWrite
        cacheWrite = Task.detached(priority: .utility) {
            await previous?.value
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
        isShutDown = true
        stopWatching()
        postTask?.cancel()
        await postTask?.value
        await cacheWrite?.value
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
