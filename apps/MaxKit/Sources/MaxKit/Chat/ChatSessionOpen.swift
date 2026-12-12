import Foundation

/// Opening conversations on `ChatSession`: the cold start and a chat opened
/// from the drawer, a side chat or the feed. The fetches are the parallel
/// rounds in `ChatOpening.swift`; this is the adapter that applies them.
extension ChatSession {

    /// Connects and opens the owner's most recent chat, or an empty one with
    /// no conversation behind it. A scheduled run's conversation never opens
    /// here; it opens from Feed.
    ///
    /// The cached history shows first, before any request, so a fresh
    /// session paints its last chat at once. Then one parallel round checks
    /// the version, lists the chats and loads the cached chat's messages,
    /// and the answer replaces the cached history. When maxd is unreachable
    /// the cached transcript stays, read-only, with the connection error.
    /// With no cache, the failure shows on the transcript as before. Any
    /// other failure is maxd answering with an error, not a lost engine, so
    /// the chat is not marked read-only for it.
    ///
    /// Returns the version check, so a root connects with this one check
    /// instead of a second. An engine on another API version leaves the
    /// chat as it is and starts no watch: the root leaves it for the
    /// update state.
    @discardableResult
    public func start() async -> Result<VersionOut, any Error> {
        isLoading = true
        defer { isLoading = false }
        let cache = await readChatCache()
        paintCachedHistory(cache)
        await loadPendingPosts()
        let round = await fetchChatStart(
            cachedConversationID: cache.load.conversationID, calls: .live(client)
        )
        if case .success(let info) = round.server {
            guard updateSide(compatibility(server: info, client: .current)) == nil else {
                return round.server
            }
            engineHasQueue = info.chatQueue == true
        }
        var opened: OpenedConversation?
        let connection: ChatConnection
        do {
            _ = try round.server.get()
            opened = try round.opened.get()
            connection = .connected(try (opened?.messages ?? []).map(chatMessage(from:)))
        } catch {
            opened = nil
            connection = isConnectionError(error)
                ? .unreachable(ownerFacingErrorText(for: error))
                : .failed(ownerFacingErrorText(for: error))
        }
        connectionState = switch connection {
        case .connected, .failed: .live
        case .unreachable: .lost
        }
        apply(resolveChatStart(connection: connection, cache: cache.load), opened: opened, cache: cache.load)
        startWatching()
        followQueuedReplies()
        flushPendingPosts()
        return round.server
    }

    /// The flags and transcript one start resolution leaves.
    private func apply(_ state: ChatStartState, opened: OpenedConversation?, cache: ChatCacheLoad) {
        switch state {
        case .live(let messages):
            detachReply()
            conversationID = opened?.id
            transcript = .idle(messages: messages)
            restorePendingBubbles()
            approvalMode = opened?.approvalMode
            approvalModeError = nil
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
            writeCache()
        case .readOnly(let messages, let savedAt, let error):
            if let cachedID = cache.conversationID { conversationID = cachedID }
            // The read-only line under the composer says why; the
            // transcript itself carries no second copy of the error.
            transcript = .idle(messages: messages)
            restorePendingBubbles()
            approvalMode = nil
            isConnected = false
            isReadOnly = true
            cacheSavedAt = savedAt
            lastConnectionError = error
        case .failed(let error):
            transcript = failingRun(with: error, in: transcript)
            approvalMode = nil
            isConnected = false
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = error
        }
    }

    /// Opens one conversation in place of the current one: loads its messages
    /// and its approval mode in one parallel round, replaces the transcript
    /// and caches it. A load that fails keeps the current chat open and
    /// shows the error on it. A connection failure marks the chat lost
    /// instead: the engine is gone, and the watch takes over from here.
    public func open(conversationID id: String) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let fetched = try await fetchConversationOpening(id: id, calls: .live(client))
            if let failure = fetched.modeFailure {
                chatCacheLogger.warning(
                    "Couldn't read the chat's approval mode: \(ownerFacingErrorText(for: failure), privacy: .public)"
                )
            }
            let messages = try fetched.opened.messages.map(chatMessage(from:))
            detachReply()
            stopSpeaking()
            conversationID = id
            approvalMode = fetched.opened.approvalMode
            approvalModeError = nil
            transcript = .idle(messages: messages)
            restorePendingBubbles()
            connectionState = .live
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
            writeCache()
        } catch {
            if isConnectionError(error) {
                await applyConnectionSignal(.unreachable, error: error, saveCache: true)
            }
            transcript = failingRun(with: ownerFacingErrorText(for: error), in: transcript)
        }
        startWatching()
        followQueuedReplies()
        flushPendingPosts()
    }

    /// A chat was deleted on maxd: it leaves the cache, and when it was the
    /// open one, the newest remaining chat opens in its place, or a new
    /// chat when none is left. A list that cannot load also lands on a new
    /// chat: the deleted transcript must not stay on screen.
    public func conversationWasDeleted(id: String) async {
        forgetCachedConversation(id: id)
        dropPendingPosts(conversationID: id)
        guard conversationID == id else { return }
        if let conversations = try? await client.conversations(query: nil),
            let newest = mainChatConversation(from: conversations)
        {
            await open(conversationID: newest.id)
        } else {
            startNewConversation()
        }
    }

    /// Shows the cached history while the first start refreshes it. Only a
    /// session with nothing on screen paints: a retry from the read-only
    /// chat keeps the transcript it already shows.
    private func paintCachedHistory(_ cache: LoadedChatCache) {
        guard conversationID == nil, transcript.messages.isEmpty, !isReadOnly,
            let cachedID = cache.load.conversationID, let messages = cache.messages
        else { return }
        conversationID = cachedID
        transcript = .idle(messages: messages)
    }

    /// The cache on disk, read, decoded and mapped off the main actor.
    private func readChatCache() async -> LoadedChatCache {
        guard let cacheStore else { return LoadedChatCache(load: .none, messages: nil) }
        return await Task.detached(priority: .userInitiated) {
            loadedChatCache(from: cacheStore)
        }.value
    }
}

/// The cache as a start reads it: the load the start resolution takes, and
/// its messages mapped for the transcript, or nil when there are none to
/// show.
struct LoadedChatCache: Sendable {
    let load: ChatCacheLoad
    let messages: [ChatMessage]?
}

extension ChatCacheLoad {
    /// The cached conversation, or nil without a readable cache.
    var conversationID: String? {
        if case .cache(let cache) = self { return cache.conversationID }
        return nil
    }
}

/// Reads one cache file and maps its messages. A cache that cannot be read
/// is kept as the failure the start resolution shows; messages that do not
/// map are logged and not painted, and the resolution reports them if the
/// engine is unreachable.
func loadedChatCache(from store: ChatCacheStore) -> LoadedChatCache {
    let load: ChatCacheLoad
    do {
        load = try store.load().map(ChatCacheLoad.cache) ?? .none
    } catch {
        load = .failed(ownerFacingErrorText(for: error))
    }
    guard case .cache(let cache) = load else { return LoadedChatCache(load: load, messages: nil) }
    do {
        return LoadedChatCache(load: load, messages: try cache.messages.map(chatMessage(from:)))
    } catch {
        chatCacheLogger.warning(
            "Couldn't map the cached chat: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
        return LoadedChatCache(load: load, messages: nil)
    }
}
