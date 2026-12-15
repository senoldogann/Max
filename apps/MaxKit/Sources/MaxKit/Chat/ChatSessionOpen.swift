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
    ///
    /// A chat selected while the start is in flight wins: the start's
    /// result, or its failure, is then logged and dropped.
    @discardableResult
    public func start() async -> Result<VersionOut, any Error> {
        let ticket = beginSelection()
        isLoading = true
        defer { endLoading(ticket) }
        await loadPendingPosts()
        let startsNew = takeStartOnNewConversation() || recoverUnheldText()
        // The chat the replaced session had open, unless this start opens a
        // new chat: one start takes it.
        let carried = takeCarriedConversationID()
        let opensCarried = startsNew ? nil : carried
        // On a new chat from here, whatever the start's outcome: a start
        // that ends read-only or failed still hands a new chat over.
        if startsNew { landedOnNewConversation = true }
        // A new chat paints and opens nothing cached, and neither does a
        // chat the old session had open: the cache may hold another chat.
        let cache =
            startsNew || opensCarried != nil
            ? LoadedChatCache(load: .none, messages: nil) : await readChatCache()
        if applies(ticket) {
            paintCachedHistory(cache)
        }
        let round: ChatStartRound
        if startsNew {
            round = await fetchNewChatStart(calls: .live(client))
        } else if let opensCarried {
            round = await fetchCarriedChatStart(id: opensCarried, calls: .live(client))
        } else {
            round = await fetchChatStart(
                cachedConversationID: cache.load.conversationID, calls: .live(client)
            )
        }
        if applies(ticket), case .success(let info) = round.server {
            guard updateSide(compatibility(server: info, client: .current)) == nil else {
                return round.server
            }
            engineHasQueue = info.chatQueue == true
            updateSkillCapability(info.supportsSkills)
            engineServesChangeToken = info.supports(.conversationChange)
            enginePushAvailable = info.pushAvailable
            engineHasMessageEdit = info.features.map { $0.contains(EngineFeature.messageEdit.rawValue) }
            engineHasScheduleHomeChat = info.features.map {
                $0.contains(EngineFeature.scheduleHomeChat.rawValue)
            }
            engineHasLiveRemoteInput = info.features.map {
                $0.contains(EngineFeature.liveRemoteInput.rawValue)
            }
            cardImages.record(engine: info)
            recordAttachmentCapability(engine: info)
            engineInfo = info
            if let liveBrowserModel {
                syncLiveControl(to: liveBrowserModel)
            }
        }
        guard applies(ticket) else {
            dropStaleLoad("start", failure: staleStartFailure(round))
            return round.server
        }
        var opened: OpenedConversation?
        let connection: ChatConnection
        do {
            _ = try round.server.get()
            opened = try round.opened.get()
            connection = .connected(try chatMessages(from: opened?.messages ?? []))
        } catch {
            opened = nil
            if let opensCarried, case .failure(let opening) = round.opened,
                case .gone = chatLoadFailure(for: opening) {
                // The chat the owner was reading is gone: leave it as any
                // deleted chat is left, with its notice and, when it holds
                // unsent text, that text in the composer of a new chat.
                conversationID = opensCarried
                await leaveDeletedChat(id: opensCarried)
                return round.server
            }
            connection = isConnectionError(error)
                ? .unreachable(
                    error: ownerFacingErrorText(for: error),
                    reason: unreachableReason(for: error)
                )
                : .failed(ownerFacingErrorText(for: error))
        }
        // The one connection value; `apply` refines a lost start with a
        // cache to read-only. A failed start is not live, so the watch's
        // next reachable poll connects the chat (task 430).
        self.connection = switch connection {
        case .connected: .live
        case .failed: .failed
        case .unreachable: .lost(readOnly: false)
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
            // A replacing session's chips adopt in `finish(replacing:)`, after this.
            clearPendingAttachments(unlessBoundTo: opened?.id)
            conversationID = opened?.id
            conversationAllowsSkills = opened == nil || opened?.origin == .chat
            landedOnNewConversation = opened == nil
            transcript = .idle(messages: messages)
            restorePendingBubbles()
            approvalMode = opened?.approvalMode
            approvalModeError = nil
            connection = .live
            cacheSavedAt = nil
            lastConnectionError = nil
            lastUnreachableReason = nil
            reloadFailures = nil
            markReached(at: .now)
            writeCache()
        case .readOnly(let messages, let savedAt, let error, let reason):
            if let cachedID = cache.conversationID {
                clearPendingAttachments(unlessBoundTo: cachedID)
                conversationID = cachedID
            }
            // The read-only line under the composer says why; the
            // transcript itself carries no second copy of the error.
            transcript = .idle(messages: messages)
            restorePendingBubbles()
            approvalMode = nil
            connection = .lost(readOnly: true)
            cacheSavedAt = savedAt
            lastConnectionError = error
            lastUnreachableReason = reason
        case .failed(let error):
            transcript = failingRun(with: error, in: transcript)
            approvalMode = nil
            // The connection value `start()` set stands: `.failed`, or
            // `.lost(readOnly: false)` with no cache to show.
            cacheSavedAt = nil
            lastConnectionError = error
            lastUnreachableReason = nil
        }
    }

    /// Opens one conversation in place of the current one: loads its messages
    /// and its approval mode in one parallel round, replaces the transcript
    /// and caches it. A chat maxd no longer has is left as a deleted one,
    /// with the notice. Any other load that fails keeps the current chat
    /// open and shows the error on it. A connection failure marks the chat lost
    /// instead: the engine is gone, and the watch takes over from here.
    /// When the current chat was deleted while this load was in flight,
    /// a failure is logged and the deleted chat is left as after any
    /// delete of the open chat, never kept on screen.
    ///
    /// The latest selection wins: an open that ends after another chat was
    /// selected is logged and dropped, success or failure, and the chat
    /// keeps loading until the latest selection's load ends.
    /// Opens one conversation, optionally scrolled to the turn one
    /// scheduled run appended to it: a feed row and a finished run's
    /// push name their run, so the owner lands on that run in the
    /// schedule's home chat instead of the chat's end (task 567). A
    /// run the transcript does not hold lands at the end, as today.
    public func open(conversationID id: String, scrollToRunID runID: String? = nil) async {
        let ticket = beginSelection()
        selectingConversationID = id
        isLoading = true
        defer { endLoading(ticket) }
        let fetched: ConversationOpening
        let messages: [ChatMessage]
        do {
            fetched = try await fetchConversationOpening(id: id, calls: .live(client))
            messages = try chatMessages(from: fetched.opened.messages)
        } catch {
            await openFailed(error, id: id, ticket: ticket)
            return
        }
        guard applies(ticket) else {
            dropStaleLoad("chat open", failure: nil)
            return
        }
        if let failure = fetched.modeFailure {
            chatCacheLogger.warning(
                "Couldn't read the chat's approval mode: \(ownerFacingErrorText(for: failure), privacy: .public)"
            )
        }
        detachReply()
        stopSpeaking()
        editingMessageID = nil
        clearPendingAttachments(unlessBoundTo: id)
        conversationID = id
        conversationAllowsSkills = fetched.opened.origin == .chat
        landedOnNewConversation = false
        approvalMode = fetched.opened.approvalMode
        approvalModeError = nil
        transcript = .idle(messages: messages)
        restorePendingBubbles()
        if let runID {
            scrollToMessageID = scheduledRunMessageID(in: messages, runID: runID)
            scrollRequestCount += 1
        }
        connection = .live
        cacheSavedAt = nil
        lastConnectionError = nil
        lastUnreachableReason = nil
        reloadFailures = nil
        markReached(at: .now)
        writeCache()
        resumeOpenChat()
    }

    /// What a failed open of `id` leaves, as `open(conversationID:)`
    /// describes it; nothing once another chat was selected.
    private func openFailed(_ error: any Error, id: String, ticket: ChatLoadTicket) async {
        guard applies(ticket) else {
            dropStaleLoad("chat open", failure: error)
            return
        }
        if chatLoadFailure(for: error) == .gone {
            await leaveDeletedChat(id: id)
            await leaveChatDeletedDuringSelection(after: error)
            return
        }
        if isConnectionError(error) {
            // A deleted chat is not cached again.
            await applyConnectionSignal(
                .unreachable, error: error, saveCache: deletedWhileSelecting != conversationID
            )
            guard applies(ticket) else {
                dropStaleLoad("chat open", failure: error)
                return
            }
        }
        guard await !leaveChatDeletedDuringSelection(after: error) else { return }
        transcript = failingRun(with: ownerFacingErrorText(for: error), in: transcript)
        resumeOpenChat()
    }

    /// Leaves the open chat when it was deleted while a selection was in
    /// flight and the latest selection just failed, and returns whether it
    /// did. The record outlives a newer selection and acts only while it
    /// names the open chat; the reopen after a delete clears it.
    @discardableResult
    private func leaveChatDeletedDuringSelection(after error: any Error) async -> Bool {
        guard let deleted = deletedWhileSelecting, deleted == conversationID else { return false }
        chatCacheLogger.warning(
            "Couldn't open the chat selected after the open one was deleted: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
        await reopenAfterDelete()
        return true
    }

    /// The watch, the reply to follow and the queued sends of the chat open now.
    private func resumeOpenChat() {
        startWatching()
        followQueuedReplies()
        flushPendingPosts()
    }

    /// A chat was deleted on maxd: it leaves the cache, and when it was the
    /// open one, or the one whose open is in flight, the newest remaining
    /// chat opens in its place, or a new chat when none is left. A list
    /// that cannot load also lands on a new chat: the deleted transcript
    /// must not stay on screen. A chat the owner selects while the list
    /// loads stays open, and so does another chat whose open is already in
    /// flight: the deleted chat only leaves the cache, and the latest
    /// selection stays the latest. If that open fails, the deleted chat is
    /// left then.
    public func conversationWasDeleted(id: String) async {
        // The deleted chat took its attachments with it.
        if attachmentConversationID == id { clearPendingAttachments(deleteUploaded: false) }
        forgetDeletedConversation(id: id)
        if let selecting = selectingConversationID, selecting != id {
            if conversationID == id { deletedWhileSelecting = id }
            return
        }
        guard (selectingConversationID ?? conversationID) == id else { return }
        await reopenAfterDelete()
    }

    /// Leaves the open chat, or the one whose open is in flight, deleted
    /// on maxd: the newest remaining chat opens in its place, or a new
    /// chat when none is left or the list cannot load.
    private func reopenAfterDelete() async {
        let ticket = beginSelection()
        // The deleted chat is being left now: an open this reopen starts
        // and that fails must not start the reopen again.
        deletedWhileSelecting = nil
        let conversations: [ConversationOut]
        do {
            conversations = try await client.conversations(query: nil)
        } catch {
            guard applies(ticket) else {
                dropStaleLoad("reopen after a delete", failure: error)
                return
            }
            chatCacheLogger.warning(
                "Couldn't list the chats after a delete: \(ownerFacingErrorText(for: error), privacy: .public)"
            )
            startNewConversation()
            return
        }
        guard applies(ticket) else {
            dropStaleLoad("reopen after a delete", failure: nil)
            return
        }
        if let newest = mainChatConversation(from: conversations) {
            await open(conversationID: newest.id)
        } else {
            startNewConversation()
        }
    }

    /// Whether a replaced session asked this start to open a new chat;
    /// the request holds for one start.
    private func takeStartOnNewConversation() -> Bool {
        defer { startsOnNewConversation = false }
        return startsOnNewConversation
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
        let scope = client.pendingChatScope()
        return await Task.detached(priority: .userInitiated) {
            loadedChatCache(from: cacheStore, scope: scope)
        }.value
    }
}

/// The failure a dropped start leaves in the log: the version check's,
/// else the opening's, or nil when both succeeded.
private func staleStartFailure(_ round: ChatStartRound) -> (any Error)? {
    if case .failure(let error) = round.server { return error }
    if case .failure(let error) = round.opened { return error }
    return nil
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

/// Reads one cache file and maps its messages. A cache another pairing
/// wrote is no cache (`scopedChatCacheLoad`). A cache that cannot be read
/// is kept as the failure the start resolution shows; messages that do not
/// map are logged and not painted, and the resolution reports them if the
/// engine is unreachable.
func loadedChatCache(from store: ChatCacheStore, scope: String) -> LoadedChatCache {
    let load: ChatCacheLoad
    do {
        load = scopedChatCacheLoad(try store.load().map(ChatCacheLoad.cache) ?? .none, scope: scope)
    } catch {
        load = .failed(ownerFacingErrorText(for: error))
    }
    guard case .cache(let cache) = load else { return LoadedChatCache(load: load, messages: nil) }
    do {
        return LoadedChatCache(load: load, messages: try chatMessages(from: cache.messages))
    } catch {
        chatCacheLogger.warning(
            "Couldn't map the cached chat: \(ownerFacingErrorText(for: error), privacy: .public)"
        )
        return LoadedChatCache(load: load, messages: nil)
    }
}
