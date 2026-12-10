import Foundation
import Observation
import os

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
    /// How risky actions run in the open conversation, from the conversation
    /// itself. Nil before one opens, or when maxd sent no mode.
    public private(set) var approvalMode: ApprovalMode?
    /// Why the last approval-mode change failed, shown by the switch that set it.
    public private(set) var approvalModeError: String?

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
    /// the failure shows on the transcript as before.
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
            connection = .unreachable(error.localizedDescription)
        }
        switch resolveChatStart(connection: connection, cache: loadCache()) {
        case .live(let messages):
            transcript = .idle(messages: messages)
            approvalMode = openedApprovalMode
            approvalModeError = nil
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            writeCache()
        case .readOnly(let messages, let savedAt, let error):
            transcript = failingRun(with: error, in: .idle(messages: messages))
            approvalMode = nil
            isConnected = false
            isReadOnly = true
            cacheSavedAt = savedAt
        case .failed(let error):
            transcript = failingRun(with: error, in: transcript)
            approvalMode = nil
            isConnected = false
            isReadOnly = false
            cacheSavedAt = nil
        }
    }

    /// The conversation the transcript shows, or nil before the first start.
    public var openConversationID: String? { conversationID }

    /// Opens one conversation in place of the current one: loads its messages, replaces
    /// the transcript and caches it. A load that fails keeps the current chat open and
    /// shows the error on it.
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
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            writeCache()
        } catch {
            transcript = failingRun(with: error.localizedDescription, in: transcript)
        }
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
            isConnected = true
            isReadOnly = false
            cacheSavedAt = nil
            writeCache()
        } catch {
            transcript = failingRun(with: error.localizedDescription, in: transcript)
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

    /// Sets how risky actions run in the open conversation. The mode updates
    /// from the conversation maxd answers with; a failure keeps the old mode
    /// and shows as `approvalModeError` by the switch.
    public func setApprovalMode(_ mode: ApprovalMode) async {
        guard let conversationID, approvalMode != mode else { return }
        do {
            let updated = try await client.setApprovalMode(
                conversationID: conversationID, mode: mode
            )
            guard self.conversationID == conversationID else { return }
            approvalMode = conversationApprovalMode(updated) ?? mode
            approvalModeError = nil
        } catch {
            guard self.conversationID == conversationID else { return }
            approvalModeError = decisionErrorMessage(for: error)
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
