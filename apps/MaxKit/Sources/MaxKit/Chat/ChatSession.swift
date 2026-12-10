import Foundation
import Observation
import os

/// A message from maxd that the chat cannot show.
public enum ChatMappingError: Error, Equatable {
    case unknownRole(String)
    case invalidID(String)
    case invalidDate(String)
}

extension ChatMappingError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .unknownRole(let role): return "Unknown message role: \(role)."
        case .invalidID(let id): return "Invalid message id: \(id)."
        case .invalidDate(let text): return "Invalid message date: \(text)."
        }
    }
}

/// A stored message as the chat shows it. Engine ids are 32 hex digits; dates are ISO 8601,
/// with or without fractional seconds (Python's `isoformat` drops them when they are zero).
public func chatMessage(from message: MessageOut) throws -> ChatMessage {
    let role: ChatMessage.Role
    switch message.role {
    case "user": role = .owner
    case "assistant": role = .assistant
    default: throw ChatMappingError.unknownRole(message.role)
    }
    return ChatMessage(
        id: try uuid(fromHex: message.id),
        role: role,
        text: message.text,
        date: try isoDate(message.createdAt),
        failure: message.failure.map(failureCaption(for:))
    )
}

func uuid(fromHex hex: String) throws -> UUID {
    let characters = Array(hex)
    guard characters.count == 32 else { throw ChatMappingError.invalidID(hex) }
    let groups = [0..<8, 8..<12, 12..<16, 16..<20, 20..<32].map { String(characters[$0]) }
    guard let id = UUID(uuidString: groups.joined(separator: "-")) else {
        throw ChatMappingError.invalidID(hex)
    }
    return id
}

func isoDate(_ text: String) throws -> Date {
    let fractional = ISO8601DateFormatter()
    fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    let whole = ISO8601DateFormatter()
    whole.formatOptions = [.withInternetDateTime]
    guard let date = fractional.date(from: text) ?? whole.date(from: text) else {
        throw ChatMappingError.invalidDate(text)
    }
    return date
}

/// One conversation with maxd: loads it, sends the owner's messages and streams the replies.
///
/// A thin adapter: every change to the transcript goes through the pure functions in
/// `ChatTranscript.swift`.
@MainActor
@Observable
public final class ChatSession {
    public private(set) var transcript = ChatTranscript.idle(messages: [])
    public private(set) var isConnected = false
    /// The transcript is cached history because maxd is unreachable: the composer
    /// is disabled and the screen says so.
    public private(set) var isReadOnly = false
    /// When the cached transcript was saved, for the line under the composer.
    public private(set) var cacheSavedAt: Date?
    /// The draft. The screen writes through `setDraft(_:)` so an edit clears the dictated flag.
    public private(set) var draft = ""
    /// Whether the draft came from dictation and was not edited since. The screen reads
    /// this to send a spoken draft; it is the only dictation flag on the draft state.
    public private(set) var draftIsDictated = false
    /// Why the last dictation start failed, shown under the composer.
    public private(set) var dictationError: DictationError?
    /// Push-to-talk dictation into the draft. It never sends.
    public let dictation = Dictation()
    /// Whether a spoken reply is being read out, for the avatar.
    public private(set) var isSpeakingReply = false

    private let client: MaxClient
    private let speaker: any ReplySpeaking
    /// The reply text not yet spoken, held back until a sentence completes.
    private var speechBuffer = ""
    /// The chat cache on disk, or nil when the Caches directory is unavailable.
    private let cacheStore: ChatCacheStore?
    private var conversationID: String?
    /// The typed text dictation started from, so partials join onto it.
    private var draftBeforeDictation = ""
    /// The draft as dictation last left it; any other text means the owner edited it.
    private var lastDictatedDraft = ""

    public init(client: MaxClient, speaker: any ReplySpeaking) {
        self.client = client
        self.speaker = speaker
        self.cacheStore = ChatCacheStore.inCachesDirectory()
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

    /// Connects and opens the most recent conversation, or a new one.
    ///
    /// When maxd is unreachable and a cache exists, the cached transcript shows
    /// read-only instead, with the connection error still shown. With no cache,
    /// the failure shows on the transcript as before.
    public func start() async {
        let connection: ChatConnection
        do {
            _ = try await client.health()
            let conversation = try await latestConversation()
            let stored = try await client.messages(conversationID: conversation.id)
            conversationID = conversation.id
            connection = .connected(try stored.map(chatMessage(from:)))
        } catch {
            connection = .unreachable(error.localizedDescription)
        }
        switch resolveChatStart(connection: connection, cache: loadCache()) {
        case .live(let messages):
            transcript = .idle(messages: messages)
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            writeCache()
        case .readOnly(let messages, let savedAt, let error):
            transcript = failingRun(with: error, in: .idle(messages: messages))
            isConnected = false
            isReadOnly = true
            cacheSavedAt = savedAt
        case .failed(let error):
            transcript = failingRun(with: error, in: transcript)
            isConnected = false
            isReadOnly = false
            cacheSavedAt = nil
        }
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
    private func writeCache() {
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

    /// Starts dictation, or stops it and puts the spoken text in the draft. The draft is
    /// never sent from here, so the owner reads it first.
    public func toggleDictation() async {
        if dictation.state == .downloading { return }
        if dictation.state == .recording {
            let spoken: String
            do {
                spoken = try await dictation.stop()
            } catch {
                // Finalization failed: keep the finalized text as the draft, and show
                // the failure under the composer instead of swallowing it.
                dictationError = (error as? DictationError) ?? .stopFailed(error.localizedDescription)
                spoken = dictation.finalizedTranscript
            }
            setDictatedDraft(composerDraft(afterDictation: spoken, existingDraft: draftBeforeDictation))
            return
        }
        dictationError = nil
        draftBeforeDictation = draft
        dictation.onPartialTranscript = { [weak self] partial in
            guard let self else { return }
            self.setDictatedDraft(
                composerDraft(afterDictation: partial, existingDraft: self.draftBeforeDictation)
            )
        }
        do {
            let locale = try dictationLocale(from: storedDictationLocaleIdentifier(defaults: .standard))
            try await dictation.start(locale: locale)
        } catch let error as DictationError {
            dictationError = error
        } catch {
            dictationError = .startFailed(error.localizedDescription)
        }
    }

    /// Records dictated text as the draft. Dictated only while the text differs from what
    /// the owner typed before dictation started.
    private func setDictatedDraft(_ text: String) {
        lastDictatedDraft = text
        draft = text
        draftIsDictated = text != draftBeforeDictation
    }

    /// Sends the draft and streams the reply into the transcript.
    ///
    /// A spoken send is one whose message came from dictation: its reply is
    /// read aloud sentence by sentence in `language`, the dictation locale
    /// the caller read. A typed send stays silent.
    ///
    /// Read-only while maxd is unreachable: the composer is disabled, and a send
    /// from anywhere else is refused rather than failing onto cached history.
    public func send(spoken: Bool, language: String) async {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !transcript.isRunning, !isReadOnly, let conversationID else { return }
        draft = ""
        draftIsDictated = false
        lastDictatedDraft = ""
        speechBuffer = ""
        if spoken {
            speaker.stop()
        }
        transcript = startingRun(with: text, at: .now, in: transcript)
        do {
            let run = try await client.sendMessage(conversationID: conversationID, text: text)
            for try await event in client.events(runID: run.runID) {
                transcript = applying(event, at: .now, to: transcript)
                if spoken {
                    speak(event, language: language)
                }
            }
        } catch {
            if spoken {
                speaker.stop()
                speechBuffer = ""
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

    /// Sends the owner's decision for one pending approval. The card shows
    /// the final state on success, and maxd's own message when the approval
    /// is no longer pending.
    public func decideApproval(id: String, allow: Bool) async {
        guard let approval = transcript.approvals.first(where: { $0.id == id }),
            approval.status == .pending, !approval.isDeciding
        else { return }
        transcript = decidingApproval(id: id, in: transcript)
        do {
            let decided = try await client.decideApproval(id: id, allow: allow)
            transcript = decidedApproval(decided, in: transcript)
        } catch {
            transcript = failingApprovalDecision(
                id: id, message: decisionErrorMessage(for: error), in: transcript
            )
        }
    }

    /// The avatar finished playing a reaction.
    public func reactionFinished(_ state: AvatarState) {
        transcript.pendingReactions = transcript.pendingReactions.filter { $0.state != state }
    }

    private func latestConversation() async throws -> ConversationOut {
        let conversations = try await client.conversations()
        if let latest = conversations.max(by: { $0.createdAt < $1.createdAt }) {
            return latest
        }
        return try await client.createConversation(title: nil)
    }
}

/// What the chat shows after `start()`, as a pure function of the connection
/// attempt and the cache on disk.
public enum ChatStartState: Equatable, Sendable {
    /// maxd answered: the live transcript, not read-only.
    case live(messages: [ChatMessage])
    /// maxd did not answer but a cache exists: the cached transcript, read-only,
    /// with the connection error still shown.
    case readOnly(messages: [ChatMessage], savedAt: Date, error: String)
    /// maxd did not answer and there is no usable cache: the error, on the
    /// transcript as it was.
    case failed(error: String)
}

private let chatCacheLogger = Logger(subsystem: "dev.senoldogan.max", category: "ChatCache")

/// What the connection attempt in `start()` found.
public enum ChatConnection: Equatable, Sendable {
    /// maxd answered with the conversation's messages.
    case connected([ChatMessage])
    /// maxd did not answer; the error's words.
    case unreachable(String)
}

/// The cache on disk, as the start resolution reads it.
public enum ChatCacheLoad: Equatable, Sendable {
    /// No cache file exists.
    case none
    /// The cached chat.
    case cache(ChatCache)
    /// The cache could not be read or decoded; the message is shown.
    case failed(String)
}

/// The state `start()` leaves the session in, from the connection attempt and the
/// cache on disk. A live connection wins over any cache; without one, the cache
/// shows read-only, and without a cache the error stands alone.
public func resolveChatStart(
    connection: ChatConnection,
    cache: ChatCacheLoad
) -> ChatStartState {
    switch connection {
    case .connected(let messages):
        return .live(messages: messages)
    case .unreachable(let error):
        switch cache {
        case .none:
            return .failed(error: error)
        case .failed(let cacheError):
            return .failed(error: cacheError)
        case .cache(let cached):
            do {
                let messages = try cached.messages.map(chatMessage(from:))
                return .readOnly(messages: messages, savedAt: cached.savedAt, error: error)
            } catch {
                return .failed(error: error.localizedDescription)
            }
        }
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
