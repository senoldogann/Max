import Foundation
import Observation
import os

/// One conversation with maxd: loads it, sends the owner's messages and streams the replies.
///
/// A thin adapter: every change to the transcript goes through the pure functions in
/// `ChatTranscript.swift`. The watch, dictation and approval methods live in
/// `ChatSessionWatch.swift`, `ChatSessionDictation.swift` and
/// `ChatSessionApprovals.swift`; the state they share is internal to MaxKit.
@MainActor
@Observable
public final class ChatSession {
    public internal(set) var transcript = ChatTranscript.idle(messages: [])
    public internal(set) var isConnected = false
    /// The transcript is cached history because maxd is unreachable: the composer
    /// is disabled and the screen says so.
    public internal(set) var isReadOnly = false
    /// When the history on screen was captured, for the line under the
    /// composer: the cache's saved time after a cold start, now when the
    /// chat goes read-only mid-conversation.
    public internal(set) var cacheSavedAt: Date?
    /// The draft. The screen writes through `setDraft(_:)` so an edit clears the dictated flag.
    public internal(set) var draft = ""
    /// Whether the draft came from dictation and was not edited since. The screen reads
    /// this to send a spoken draft; it is the only dictation flag on the draft state.
    public internal(set) var draftIsDictated = false
    /// Why the last dictation start failed, shown under the composer.
    public internal(set) var dictationError: DictationError?
    /// Push-to-talk dictation into the draft. It never sends.
    public let dictation = Dictation()
    /// Whether a spoken reply is being read out, for the avatar.
    public private(set) var isSpeakingReply = false
    /// How risky actions run in the open conversation, from the conversation
    /// itself. Nil before one opens, or when maxd sent no mode.
    public internal(set) var approvalMode: ApprovalMode?
    /// Why the last approval-mode change failed, shown by the switch that set it.
    public internal(set) var approvalModeError: String?
    /// Whether the chat can reach maxd, as the connection watch observes
    /// it. The roots watch this to move the app to its offline state and
    /// to reconnect with a fresh client when the token is rejected.
    public internal(set) var connectionState: ChatConnectionState = .live
    /// The last connection error's words, for the offline reason the roots
    /// show. Nil while live.
    public internal(set) var lastConnectionError: String?
    /// A conversation is loading: the first start, or a chat opened from
    /// the drawer or the feed. The screen shows a spinner instead of an
    /// empty transcript.
    public internal(set) var isLoading = false
    /// A stop request for the running reply is in flight, so a second tap sends no second one.
    var isStoppingRun = false

    let client: MaxClient
    /// How a Full Auto loosening signs its device proof. Live against
    /// the client and this device's key; tests replace it with a stub.
    var proofFlow: DeviceProofFlow
    let speaker: any ReplySpeaking
    /// The reply text not yet spoken, held back until a sentence completes.
    var speechBuffer = ""
    /// The chat cache on disk, or nil when the Caches directory is unavailable.
    let cacheStore: ChatCacheStore?
    var conversationID: String?
    /// The watch polling the engine while the chat is open, or nil before
    /// the first start and after `stopWatching()`.
    var watchTask: Task<Void, Never>?
    var replyTask: Task<Void, Never>?
    var replyGeneration = UUID()
    var postTask: Task<Void, Never>?
    var posts: [PendingChatSend] = []
    var pendingStore: PendingChatStore?
    var loadedPendingPosts = false
    var acceptsPosts = true
    var retryPost: PendingChatSend?
    var spokenRuns: [String: String] = [:]
    var engineHasQueue: Bool?
    /// Failed polls in a row. One failure can be a blip on the tailnet, so
    /// the chat goes read-only only after `lostAfterFailures` of them.
    var consecutiveFailures = 0
    /// Whether the app is in the foreground. The watch pauses while it is
    /// not, so a backgrounded app sends no polls.
    var isForegroundActive = true

    /// How often the watch polls the engine, and how many failed polls in a
    /// row mean it is gone: two polls at this interval notice a loss within
    /// about four seconds, inside the five-second budget, without marking
    /// the chat read-only on one dropped packet.
    static let watchPollInterval: Duration = .seconds(2)
    static let lostAfterFailures = 2
    /// The typed text dictation started from, so partials join onto it.
    var draftBeforeDictation = ""
    /// The draft as dictation last left it; any other text means the owner edited it.
    var lastDictatedDraft = ""

    /// `cacheStore` is where the chat keeps its history for unreachable starts:
    /// the apps pass `ChatCacheStore.inCachesDirectory()`, tests a temporary
    /// directory or nil, so they never touch the owner's cache.
    public init(client: MaxClient, speaker: any ReplySpeaking, cacheStore: ChatCacheStore?) {
        self.client = client
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        self.speaker = speaker
        self.cacheStore = cacheStore
        speaker.onSpeakingChanged = { [weak self] speaking in
            self?.isSpeakingReply = speaking
        }
    }

    public var avatarState: AvatarState {
        var snapshot = avatarSnapshot(of: transcript, isConnected: isConnected)
        snapshot.isVoiceActive = isSpeakingReply
        return resolveAvatarState(snapshot)
    }

    /// The shared browser stream for the chat's live card and sheet, created
    /// when the card first shows. One model for both views: the card and the
    /// sheet refcount its stream, so closing one never stops the other while
    /// it is still on screen.
    public private(set) var liveBrowserModel: LiveViewModel?

    /// The shared browser stream model, creating it on first use. Nil when the
    /// client has no live URL. The model lives with the session, so a new
    /// session after a reconnect never reuses a model bound to the old token.
    public func makeLiveBrowserModel() async -> LiveViewModel? {
        if let liveBrowserModel { return liveBrowserModel }
        guard let model = await client.makeChatLiveView() else { return nil }
        liveBrowserModel = model
        return model
    }

    /// Connects and opens the owner's most recent chat, or an empty one with
    /// no conversation behind it. A scheduled run's conversation never opens
    /// here; it opens from Feed.
    ///
    /// When maxd is unreachable and a cache exists, the cached transcript shows
    /// read-only instead, with the connection error still shown. With no cache,
    /// the failure shows on the transcript as before. Any other failure is
    /// maxd answering with an error, not a lost engine, so the chat is not
    /// marked read-only for it.
    public func start() async {
        isLoading = true
        defer { isLoading = false }
        await loadPendingPosts()
        let connection: ChatConnection
        var openedApprovalMode: ApprovalMode?
        do {
            let info = try await client.serverInfo()
            engineHasQueue = info.chatQueue == true
            if let conversation = try await mainChatToOpen() {
                let stored = try await client.messages(conversationID: conversation.id)
                conversationID = conversation.id
                openedApprovalMode = conversationApprovalMode(conversation)
                connection = .connected(try stored.map(chatMessage(from:)))
            } else {
                conversationID = nil
                openedApprovalMode = nil
                connection = .connected([])
            }
        } catch {
            if isConnectionError(error) {
                connection = .unreachable(ownerFacingErrorText(for: error))
            } else {
                connection = .failed(ownerFacingErrorText(for: error))
            }
        }
        connectionState = switch connection {
        case .connected: .live
        case .unreachable: .lost
        case .failed: .live
        }
        let cache = loadCache()
        switch resolveChatStart(connection: connection, cache: cache) {
        case .live(let messages):
            detachReply()
            transcript = .idle(messages: messages)
            restorePendingBubbles()
            approvalMode = openedApprovalMode
            approvalModeError = nil
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
            writeCache()
        case .readOnly(let messages, let savedAt, let error):
            if case .cache(let history) = cache { conversationID = history.conversationID }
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
        startWatching()
        followQueuedReplies()
        flushPendingPosts()
    }

    /// The conversation the transcript shows, or nil before the first start.
    public var openConversationID: String? { conversationID }

    /// Whether the ask-first switch can change the mode: in a known
    /// conversation, or in a new chat that gets its conversation on the tap.
    public var canSetApprovalMode: Bool { approvalMode != nil || conversationID == nil }

    /// Opens one conversation in place of the current one: loads its messages, replaces
    /// the transcript and caches it. A load that fails keeps the current chat open and
    /// shows the error on it. A connection failure marks the chat lost instead:
    /// the engine is gone, and the watch takes over from here.
    public func open(conversationID id: String) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let stored = try await client.messages(conversationID: id)
            // The messages route carries no approval mode, so read it from the
            // conversation list; a list that fails leaves the mode unknown
            // instead of keeping the owner out of the chat they asked for.
            let listed = try? await client.conversations(query: nil)
            detachReply()
            stopSpeaking()
            conversationID = id
            approvalMode = listed?.first(where: { $0.id == id }).flatMap(conversationApprovalMode)
            approvalModeError = nil
            transcript = .idle(messages: try stored.map(chatMessage(from:)))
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

    /// Opens an empty chat with no conversation behind it. The conversation
    /// is created on the first send, so a chat the owner never sends in
    /// never reaches maxd or the drawer.
    ///
    /// The connection stays as the watch last saw it: a new chat while maxd
    /// is unreachable stays offline, and the watch brings it back.
    public func startNewConversation() {
        detachReply()
        stopSpeaking()
        conversationID = nil
        approvalMode = nil
        approvalModeError = nil
        transcript = .idle(messages: [])
        if connectionState == .live {
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
        }
        startWatching()
        followQueuedReplies()
        flushPendingPosts()
    }

    /// The cache on disk, as the start resolution reads it: none, a cache, or why
    /// it could not be read.
    private func loadCache() -> ChatCacheLoad {
        guard let cacheStore else { return .none }
        do {
            guard let cache = try cacheStore.load() else { return .none }
            return .cache(cache)
        } catch {
            return .failed(ownerFacingErrorText(for: error))
        }
    }

    /// Saves the transcript for the next unreachable start. A cache that cannot be
    /// written does not break the chat: the next start simply has no cache.
    func writeCache() {
        guard let cacheStore, let conversationID else { return }
        let unaccepted = Set(posts.map(\.id)).union(retryPost.map { [$0.id] } ?? [])
        let messages = transcript.messages.filter { !unaccepted.contains($0.id) }
        let cache = ChatCache(
            version: ChatCache.currentVersion,
            conversationID: conversationID,
            messages: messages.map { messageOut(from: $0, conversationID: conversationID) },
            savedAt: .now
        )
        do {
            try cacheStore.save(cache)
        } catch {
            chatCacheLogger.warning(
                "Couldn't write the chat cache: \(ownerFacingErrorText(for: error), privacy: .public)"
            )
        }
    }

    /// The text field's write: a change away from the dictated text clears the dictated flag.
    public func setDraft(_ newValue: String) {
        draft = newValue
        if newValue != lastDictatedDraft {
            draftIsDictated = false
        }
    }

    /// Puts text back in the composer, as a reconnect does with the draft
    /// the chat it replaced was holding. A dictated draft stays dictated,
    /// so its reply is still read aloud when it is sent.
    public func restoreDraft(_ text: String, dictated: Bool) {
        draft = text
        draftIsDictated = dictated
        lastDictatedDraft = dictated ? text : ""
    }

    /// Stops reading the reply aloud and drops what was queued.
    public func stopSpeaking() {
        speaker.stop()
        speechBuffer = ""
    }

    /// Feeds one run event to the speaker: complete sentences as they stream,
    /// the held-back tail when the run ends, silence when it fails.
    func speak(_ event: RunEvent, language: String) {
        switch event {
        case .textDelta(let text):
            speechBuffer += text
            enqueueSpeakable(language: language, isFinal: false)
        case .toolCall, .approvalRequested:
            // The reply pauses for a tool or the owner's decision; what it said so far is complete.
            enqueueSpeakable(language: language, isFinal: true)
        case .done:
            enqueueSpeakable(language: language, isFinal: true)
        case .error:
            speaker.stop()
            speechBuffer = ""
        case .started, .usage, .approvalResolved:
            break
        }
    }

    private func enqueueSpeakable(language: String, isFinal: Bool) {
        let result = speakableSentences(buffer: speechBuffer, isFinal: isFinal)
        speechBuffer = result.rest
        for sentence in result.sentences {
            speaker.enqueue(sentence, language: language)
        }
    }

    /// The avatar finished playing a reaction.
    public func reactionFinished(_ state: AvatarState) {
        transcript.pendingReactions = transcript.pendingReactions.filter { $0.state != state }
    }

    /// The open conversation's id, creating it on the first send so a chat
    /// the owner never sends in never reaches maxd.
    func ensureConversationID() async throws -> String {
        if let conversationID { return conversationID }
        let conversation = try await client.createConversation(title: nil)
        self.conversationID = conversation.id
        approvalMode = conversationApprovalMode(conversation)
        return conversation.id
    }

    /// The owner's chat with the newest activity, or nil when there is none
    /// yet (only scheduled conversations, or none at all). Nil opens an
    /// empty chat with no conversation behind it: the conversation is
    /// created on the first send, so opening a new chat never leaves an
    /// empty one behind.
    private func mainChatToOpen() async throws -> ConversationOut? {
        mainChatConversation(from: try await client.conversations(query: nil))
    }
}

/// The message the approval card shows when sending a decision fails: the
/// `detail` maxd answered with, such as its 409 for an approval that is no
/// longer pending, and the error's own words otherwise.
func decisionErrorMessage(for error: Error) -> String {
    if let clientError = error as? MaxClientError,
        case .http(_, let body) = clientError,
        let fields = try? JSONDecoder().decode([String: String].self, from: Data(body.utf8)),
        let detail = fields["detail"]
    {
        return detail
    }
    return ownerFacingErrorText(for: error)
}
