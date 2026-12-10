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

    let client: MaxClient
    private let speaker: any ReplySpeaking
    /// The reply text not yet spoken, held back until a sentence completes.
    private var speechBuffer = ""
    /// The chat cache on disk, or nil when the Caches directory is unavailable.
    private let cacheStore: ChatCacheStore?
    var conversationID: String?
    /// The watch polling the engine while the chat is open, or nil before
    /// the first start and after `stopWatching()`.
    var watchTask: Task<Void, Never>?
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

    func makeChatLiveView() async -> LiveViewModel? {
        await client.makeChatLiveView()
    }

    /// Connects and opens the owner's most recent chat, or a new one. A
    /// scheduled run's conversation never opens here; it opens from Feed.
    ///
    /// When maxd is unreachable and a cache exists, the cached transcript shows
    /// read-only instead, with the connection error still shown. With no cache,
    /// the failure shows on the transcript as before. Any other failure is
    /// maxd answering with an error, not a lost engine, so the chat is not
    /// marked read-only for it.
    public func start() async {
        let connection: ChatConnection
        var openedApprovalMode: ApprovalMode?
        do {
            _ = try await client.health()
            let conversation = try await mainChatToOpen()
            let stored = try await client.messages(conversationID: conversation.id)
            conversationID = conversation.id
            openedApprovalMode = conversationApprovalMode(conversation)
            connection = .connected(try stored.map(chatMessage(from:)))
        } catch {
            if isConnectionError(error) {
                connection = .unreachable(error.localizedDescription)
            } else {
                connection = .failed(error.localizedDescription)
            }
        }
        connectionState = switch connection {
        case .connected: .live
        case .unreachable: .lost
        case .failed: .live
        }
        switch resolveChatStart(connection: connection, cache: loadCache()) {
        case .live(let messages):
            transcript = .idle(messages: messages)
            approvalMode = openedApprovalMode
            approvalModeError = nil
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            lastConnectionError = nil
            writeCache()
        case .readOnly(let messages, let savedAt, let error):
            transcript = failingRun(with: error, in: .idle(messages: messages))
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
    }

    /// The conversation the transcript shows, or nil before the first start.
    public var openConversationID: String? { conversationID }

    /// Opens one conversation in place of the current one: loads its messages, replaces
    /// the transcript and caches it. A load that fails keeps the current chat open and
    /// shows the error on it. A connection failure marks the chat lost instead:
    /// the engine is gone, and the watch takes over from here.
    public func open(conversationID id: String) async {
        do {
            let stored = try await client.messages(conversationID: id)
            // The messages route carries no approval mode, so read it from the
            // conversation list; a list that fails leaves the mode unknown
            // instead of keeping the owner out of the chat they asked for.
            let listed = try? await client.conversations(query: nil)
            stopSpeaking()
            conversationID = id
            approvalMode = listed?.first(where: { $0.id == id }).flatMap(conversationApprovalMode)
            approvalModeError = nil
            transcript = .idle(messages: try stored.map(chatMessage(from:)))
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
            transcript = failingRun(with: error.localizedDescription, in: transcript)
        }
        startWatching()
    }

    /// Starts a conversation through the API and shows an empty transcript for it.
    public func startNewConversation() async {
        do {
            let conversation = try await client.createConversation(title: nil)
            stopSpeaking()
            conversationID = conversation.id
            approvalMode = conversationApprovalMode(conversation)
            approvalModeError = nil
            transcript = .idle(messages: [])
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
            transcript = failingRun(with: error.localizedDescription, in: transcript)
        }
        startWatching()
    }

    /// The cache on disk, as the start resolution reads it: none, a cache, or why
    /// it could not be read.
    private func loadCache() -> ChatCacheLoad {
        guard let cacheStore else { return .none }
        do {
            guard let cache = try cacheStore.load() else { return .none }
            return .cache(cache)
        } catch {
            return .failed(error.localizedDescription)
        }
    }

    /// Saves the transcript for the next unreachable start. A cache that cannot be
    /// written does not break the chat: the next start simply has no cache.
    func writeCache() {
        guard let cacheStore, let conversationID else { return }
        let cache = ChatCache(
            version: ChatCache.currentVersion,
            conversationID: conversationID,
            messages: transcript.messages.map { messageOut(from: $0, conversationID: conversationID) },
            savedAt: .now
        )
        do {
            try cacheStore.save(cache)
        } catch {
            chatCacheLogger.warning(
                "Couldn't write the chat cache: \(error.localizedDescription, privacy: .public)"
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

    /// Sends the draft and streams the reply into the transcript.
    ///
    /// A spoken send is one whose message came from dictation: its reply is
    /// read aloud sentence by sentence in `language`, the dictation locale
    /// the caller read. A typed send stays silent.
    ///
    /// Read-only while maxd is unreachable: the composer is disabled, and a send
    /// from anywhere else is refused rather than failing onto cached history.
    /// A send that fails because maxd is gone puts the text back in the
    /// composer and marks the chat lost: the message stays on screen as
    /// sent, and the owner sends it again once maxd is back, when the
    /// reload drops the copy that never arrived.
    public func send(spoken: Bool, language: String) async {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !transcript.isRunning, !isReadOnly, let conversationID else { return }
        let wasDictated = draftIsDictated
        draft = ""
        draftIsDictated = false
        lastDictatedDraft = ""
        speechBuffer = ""
        if spoken {
            speaker.stop()
        }
        transcript = startingRun(with: text, at: .now, in: transcript)
        var sent = false
        do {
            let run = try await client.sendMessage(conversationID: conversationID, text: text)
            sent = true
            for try await event in client.events(runID: run.runID) {
                // The owner switched chats: the run goes on in maxd, and its reply
                // loads with that chat's history when they come back.
                guard self.conversationID == conversationID else { return }
                transcript = applying(event, at: .now, to: transcript)
                if spoken {
                    speak(event, language: language)
                }
            }
        } catch {
            guard self.conversationID == conversationID else { return }
            if spoken {
                speaker.stop()
                speechBuffer = ""
            }
            if isConnectionError(error) {
                transcript = endingRun(transcript)
                if !sent {
                    draft = text
                    draftIsDictated = wasDictated
                    lastDictatedDraft = wasDictated ? text : ""
                }
                // A message that never reached maxd is not history: skip
                // the cache write, so a relaunch shows what maxd holds.
                await applyConnectionSignal(.unreachable, error: error, saveCache: sent)
                return
            }
            transcript = failingRun(with: error.localizedDescription, in: transcript)
        }
        writeCache()
    }

    /// Stops reading the reply aloud and drops what was queued.
    public func stopSpeaking() {
        speaker.stop()
        speechBuffer = ""
    }

    /// Feeds one run event to the speaker: complete sentences as they stream,
    /// the held-back tail when the run ends, silence when it fails.
    private func speak(_ event: RunEvent, language: String) {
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
        case .usage, .approvalResolved:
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

    /// The owner's chat with the newest activity, or a new one when there is
    /// none yet (only scheduled conversations, or none at all).
    private func mainChatToOpen() async throws -> ConversationOut {
        if let main = mainChatConversation(from: try await client.conversations(query: nil)) {
            return main
        }
        return try await client.createConversation(title: nil)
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
    return error.localizedDescription
}
