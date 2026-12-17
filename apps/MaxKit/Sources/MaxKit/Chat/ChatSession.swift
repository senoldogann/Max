import Foundation
import Observation
import os

/// One conversation with maxd: loads it, sends the owner's messages and streams the replies.
///
/// A thin adapter: every change to the transcript goes through the pure functions in
/// `ChatTranscript.swift`. Starting and opening conversations, the watch,
/// dictation and approval methods live in `ChatSessionOpen.swift`,
/// `ChatSessionWatch.swift`, `ChatSessionDictation.swift` and
/// `ChatSessionApprovals.swift`; the state they share is internal to MaxKit.
@MainActor
@Observable
public final class ChatSession {
    public internal(set) var transcript = ChatTranscript.idle(messages: [])
    /// When the history on screen was captured, for the line under the
    /// composer: the cache's saved time after a cold start, now when the
    /// chat goes read-only mid-conversation.
    public internal(set) var cacheSavedAt: Date?
    /// The draft. The screen writes through `setDraft(_:)` so an edit clears the dictated flag.
    public internal(set) var draft = ""
    /// Whether the draft came from dictation and was not edited since. The screen reads
    /// this to send a spoken draft; it is the only dictation flag on the draft state.
    public internal(set) var draftIsDictated = false
    /// Advances on every draft write, so a send that resumes after an
    /// await can tell its own draft from a newer one the owner typed
    /// meanwhile (task 720).
    var draftGeneration: UInt64 = 0
    /// True after text was put in the composer for the owner to finish, until the
    /// composer takes focus. See `insertIntoComposer(_:)`.
    public internal(set) var isComposerFocusRequested = false
    /// The card the next message replies to, drawn as the chip above the
    /// composer; see `ChatSessionReply.swift`.
    public internal(set) var replyTarget: ChatReplyTarget?
    /// Whether the reply focus layer (task 926) is up; closing it only
    /// drops back to the chip, sending or clearing takes it down.
    public internal(set) var isReplyFocusPresented = false
    /// Why the last dictation start failed, shown under the composer.
    public internal(set) var dictationError: DictationError?
    /// Push-to-talk dictation into the draft. It never sends.
    public let dictation: Dictation
    /// Whether a spoken reply is being read out, for the avatar.
    public private(set) var isSpeakingReply = false
    /// How risky actions run in the open conversation, from the conversation
    /// itself. Nil before one opens, or when maxd sent no mode.
    public internal(set) var approvalMode: ApprovalMode?
    /// Why the last approval-mode change failed, shown by the switch that set it.
    public internal(set) var approvalModeError: String?
    /// The shared Never ask indicator state (task 933), which the
    /// Permissions screen also writes; tests replace it with their
    /// own store. See `ChatSessionNeverAsk.swift`.
    var neverAskStore: NeverAskIndicatorStore {
        didSet { neverAskStore.bind(to: client) }
    }
    /// What the composer's pill shows for this session's engine.
    public var neverAskIndicator: NeverAskIndicator {
        neverAskStore.indicator(for: client)
    }
    /// When the policy was last fetched for the pill, so the
    /// watch poll refetches only when it is due.
    @ObservationIgnored var neverAskLastAttempt: Date?
    /// One policy fetch at a time, without losing a forced request
    /// that arrives during one.
    @ObservationIgnored var neverAskGate = RefreshGate()
    /// The connection as one value: reachability and the flags the
    /// screen reads derive from it (task 430), so they cannot disagree.
    var connection: ChatSessionConnection = .starting
    /// Whether the chat can reach maxd, as the connection watch observes
    /// it. The roots watch this to move the app to its offline state and
    /// to reconnect with a fresh client when the token is rejected.
    public var connectionState: ChatConnectionState { connection.reachability }
    public var isConnected: Bool { connection.isConnected }
    /// The transcript is cached history because maxd is unreachable: the composer
    /// is disabled and the screen says so.
    public var isReadOnly: Bool { connection.isReadOnly }
    /// The last connection error's words, for the offline reason the roots
    /// show. Nil while live.
    public internal(set) var lastConnectionError: String?
    /// Why the last failed call left: what the offline line needs to name a
    /// likely cause. Nil while live, or before the first failure.
    public internal(set) var lastUnreachableReason: UnreachableReason?
    /// When maxd last answered this iPhone, kept across launches so a cold
    /// start offline can still say how long the Mac has been gone.
    public internal(set) var lastReachedAt: Date?
    /// A notice the chat shows once, such as the open chat having been
    /// deleted on another device; nil after the owner dismisses it.
    public internal(set) var notice: ChatSessionNotice?
    /// A conversation is loading: the first start, or a chat opened from
    /// the drawer or the feed. The screen shows a spinner instead of an
    /// empty transcript.
    public internal(set) var isLoading = false
    /// The run a stop request is in flight for, so a second tap on the
    /// same run sends no second one and another run's stop is never
    /// blocked by it (task 430).
    var stoppingRunID: String?
    var isStoppingRun: Bool { stoppingRunID != nil }
    /// The pending cards the transcript currently shows on screen, as
    /// the chat screen reports them. The waiting caption hides while
    /// the transcript's pending card is among them (decision 3317: one
    /// place per thing).
    public internal(set) var visiblePendingCards: Set<PendingChatCard> = []
    /// Taps on the waiting caption, counted so the chat screen scrolls
    /// to the pending card on every tap, even a repeat.
    public internal(set) var pendingCardScrollRequests = 0
    /// Whether the in-chat live card is on screen right now, as the chat
    /// screen reports it. The mini player floats only while the card is
    /// scrolled out of view, so the same picture never shows twice.
    public internal(set) var liveCardVisible = false
    /// Taps on the chrome's watch button, counted so the chat screen opens
    /// the full viewer on every tap, even a repeat.
    public internal(set) var liveViewerRequests = 0

    let client: MaxClient
    /// The card pictures of this session's replies, loaded through
    /// its client once the engine lists `card_media` (task 626).
    public let cardImages: CardImageLoader
    /// The attachment pictures and files of this session's messages,
    /// loaded through its client once the engine lists `attachments`
    /// (task 574), like `cardImages`.
    public let attachmentLoader: AttachmentLoader
    /// The composer's attachment chips, in pick order; see
    /// `ChatSessionAttachments.swift`.
    public internal(set) var pendingAttachments: [PendingAttachment] = []
    /// Whether the engine lists `attachments` in its version
    /// features. Nil before a version check, and on an engine that
    /// has no features list; either way nothing attaches and a
    /// picture's bytes are not requested (tasks 574 and 623).
    var engineHasAttachments: Bool?
    /// The attachment limits the engine last published; nil before
    /// a version answer, when the design's table stands in.
    var attachmentLimits: AttachmentLimitsOut?
    /// The picked and prepared bytes behind each chip, keyed by
    /// chip id, kept out of the chips' observed state.
    @ObservationIgnored var attachmentWork: [UUID: AttachmentWork] = [:]
    /// Each chip's prepare-and-upload task, for cancellation.
    @ObservationIgnored var attachmentTasks: [UUID: Task<Void, Never>] = [:]
    /// The conversation the chips belong to, set when the first
    /// upload binds (creating a new chat's conversation on the
    /// pick); nil while no chip has bound or none are held.
    var attachmentConversationID: String?
    /// How a Full Auto loosening signs its device proof. Live against
    /// the client and this device's key; tests replace it with a stub.
    var proofFlow: DeviceProofFlow
    @ObservationIgnored var haptic: @MainActor (ChatHaptic) -> Void = playHaptic
    let speaker: any ReplySpeaking
    /// The reply text not yet spoken, held back until a sentence completes.
    var speechBuffer = ""
    /// The run whose reply is being read aloud now, nil when none is.
    var speakingRunID: String?
    /// The run Stop speaking silenced: its later deltas stay silent,
    /// and the next run speaks again.
    var silencedRunID: String?
    /// Reply text the hidden segment holds that the transcript does not
    /// publish yet; see `streaming(_:at:into:pending:locale:)`.
    @ObservationIgnored var pendingReply = ChatPendingReply.empty
    /// The last cache write, which the next one waits for so writes land in order.
    @ObservationIgnored var cacheWrite: Task<Void, Never>?
    /// The chat cache on disk, or nil when the Caches directory is unavailable.
    let cacheStore: ChatCacheStore?
    /// Where the last time maxd answered is kept, or nil in tests and on the
    /// Mac, which never shows the phone's cause line.
    let lastReached: LastReachedStore?
    var conversationID: String?
    /// The conversation creation in flight for a new chat, shared by every
    /// caller that needs the conversation before it exists: a send racing
    /// an approval-mode change (or a second send) joins this one creation
    /// instead of creating a second conversation. The token tells the
    /// caller that clears it from a later creation. Nil once it ends.
    @ObservationIgnored var conversationCreation: (token: UUID, task: Task<ConversationOut, Error>)?
    /// Advances on every action that selects a conversation: opening one,
    /// the cold start, a new chat and the reopen after a delete. A load
    /// applies its result only while its generation is still this one; see
    /// `chatLoadApplies(_:currentGeneration:openConversationID:)`.
    var selectionGeneration: UInt64 = 0
    /// The message the composer is editing, if any: sending revises that
    /// message instead of starting a new turn.
    public internal(set) var editingMessageID: UUID?
    /// The conversation the latest selection is still loading, set by
    /// `open(conversationID:)` and cleared when that load ends or another
    /// selection starts; nil when no open is in flight.
    var selectingConversationID: String?
    /// The open conversation, deleted while another chat's open was in
    /// flight: that open, if it fails, leaves the deleted chat through the
    /// reopen after a delete instead of showing its failure there. A newer
    /// selection keeps it; it is cleared when the latest selection's load
    /// ends and when the reopen after a delete starts. It only acts while
    /// it names the open conversation.
    var deletedWhileSelecting: String?
    /// The watch polling the engine while the chat is open, or nil before
    /// the first start and after `stopWatching()`.
    var watchTask: Task<Void, Never>?
    /// The session's lifecycle as one value (task 430): whether the root
    /// replaced it, whether it still accepts posts and whether it may
    /// still write the cache derive from it.
    var lifecycle: ChatSessionLifecycle = .active
    /// The root replaced this session: `stopWatching()` was called. It
    /// never watches, follows a reply or posts again, and every load still
    /// in flight is stale; see `applies(_:)`.
    var isDiscarded: Bool { lifecycle != .active }
    var acceptsPosts: Bool { lifecycle == .active }
    /// Set by `shutDown()`: the session writes no cache after it.
    var isShutDown: Bool { lifecycle == .shutDown }
    /// Chats this device's drawer is deleting or deleted. A 404 for one of
    /// them is this device's own delete, so it shows no notice and keeps
    /// nothing of the chat.
    var conversationsDeletedHere: Set<String> = []
    /// Journal entries recovered from a chat deleted on another device
    /// whose text the draft holds: acknowledged once the owner sends the
    /// draft or empties the composer, and handed to a replacing session.
    var draftRecoveredIDs: Set<UUID> = []
    /// Recovered entries the replaced session's draft held at
    /// `prepare(replacing:)`: never recovered or posted again, but not this
    /// session's to acknowledge until `finish(replacing:)` shows their text
    /// and moves them to `draftRecoveredIDs`.
    var handedOverRecoveredIDs: Set<UUID> = []
    /// Every recovered entry this session acknowledged, handed to a
    /// replacing session so text the owner already sent or cleared is not
    /// put back.
    var acknowledgedRecoveredIDs: Set<UUID> = []
    /// The owner is on a new chat with no conversation yet, chosen or
    /// landed on; see `handover()`.
    var landedOnNewConversation = false
    /// Set by `prepare(replacing:)`: the next start opens a new chat
    /// instead of the newest one. The start clears it.
    var startsOnNewConversation = false
    /// Set by `prepare(replacing:)`: the chat the replaced session had
    /// open, which the next start opens in place of the newest chat, so a
    /// return to maxd leaves an owner reading an older chat where they
    /// were. The start clears it; see `takeCarriedConversationID()`.
    var carriedConversationID: String?
    /// What `prepare(replacing:)` was given, so `finish(replacing:)` sees
    /// what changed on the replaced session while this one started.
    var preparedHandover: ChatSessionHandover?
    /// A return from a lost engine is running; a second one waits for the
    /// next poll instead of loading the chat again.
    var isReturningLive = false
    var replyTask: Task<Void, Never>?
    var replyGeneration = UUID()
    var postTask: Task<Void, Never>?
    var posts: [PendingChatSend] = []
    var pendingStore: PendingChatStore?
    var loadedPendingPosts = false
    /// Queued notification replies shown in this chat (task 461).
    @ObservationIgnored var shownNotificationReplyIDs: Set<UUID> = []
    /// Failed replies whose retry is in flight (task 930): no double send.
    var retryingNotificationReplyIDs: Set<UUID> = []
    /// Notice removal for a landed/dismissed failed reply; tests record.
    @ObservationIgnored var notificationReplyNotices: any NotificationReplyNoticePosting =
        SystemNotificationReplyNotices()
    /// One retry post of a failed reply; nil uses this session's client.
    /// The Mac sets the bound-origin send and verified origin (task 936):
    /// a retry sends only an entry whose origin matches, never through
    /// another device. Nil origin closure is the iPhone (no origins).
    @ObservationIgnored public var notificationReplySend: (@MainActor (QueuedNotificationReply) async throws -> Void)?
    @ObservationIgnored public var notificationReplyOrigin: (@MainActor () -> String?)?
    /// Failed replies whose chat is not open (task 936): copy/dismiss
    /// stay reachable when that chat is gone, never a send elsewhere.
    var orphanedFailedReplies: [QueuedNotificationReply] = []
    var retryPost: PendingChatSend?
    var spokenRuns: [String: String] = [:]
    var engineHasQueue: Bool?
    /// The authenticated version's optional skills feature. Nil until discovered.
    var engineHasSkills: Bool?
    public var supportsSkills: Bool { engineHasSkills == true }
    var conversationAllowsSkills = false
    var skillCatalog: [SkillSummary]?
    var skillPin: SkillSummary?
    var skillReviewSlug: String?
    var skillIssue: SkillDraftIssue?
    var skillScope = UUID()
    @ObservationIgnored var skillCatalogRequest: UUID?

    var verifiedPushAvailability: PushAvailability = .unverified
    var pushVersionProbe = 0
    public var pushAvailability: PushAvailability {
        isConnected && !isDiscarded ? verifiedPushAvailability : .unverified
    }
    /// Whether the engine lists `message_edit` in its version features. Nil
    /// before a version check, and on an engine that has no features list.
    var engineHasMessageEdit: Bool?
    /// Whether the engine lists `live_remote_input` in its version
    /// features. Nil before a version check, and on an engine that has
    /// no features list; either way no control buttons show.
    var engineHasLiveRemoteInput: Bool?
    /// Whether the engine lists `schedule_home_chat` in its version
    /// features (task 567). Nil before a version check, and on an
    /// engine that has no features list: a scheduled event then reads
    /// as it does today, the owner's bubble.
    var engineHasScheduleHomeChat: Bool?
    /// The engine's last version answer, kept so a guarded route's
    /// client method can check its capability before sending (the
    /// resume route, task 346). Nil before a version check.
    var engineInfo: VersionOut? {
        // One source for the attachments capability, whoever records
        // the answer (task 623's tests set it directly); only the
        // update-needed path overrides it, to false. Recording an
        // answer also stamps when it was fetched, so a later replay
        // of the cached copy keeps its age (task 943).
        didSet {
            engineHasAttachments = engineInfo?.features.map {
                $0.contains(EngineFeature.attachments.rawValue)
            }
            engineInfoFetchedAt = engineInfo == nil ? nil : .now
        }
    }
    /// When `engineInfo` was fetched from the authenticated
    /// version route; nil before the first answer.
    var engineInfoFetchedAt: Date?
    /// The message whose cut-off run a resume call is in flight for, so
    /// a second tap sends no second one and its button spins.
    public internal(set) var resumingMessageID: UUID?
    /// Picture bytes already fetched, by attachment id, so scrolling
    /// a picture out of the lazy transcript and back, or opening it
    /// large, does not fetch it again. Bounded by bytes.
    @ObservationIgnored var pictureCache = ChatPictureCache()
    /// Picture fetches in flight, by id, so concurrent asks share one.
    @ObservationIgnored var pictureLoads: [String: Task<Data, any Error>] = [:]
    /// The one-shot scroll ask a feed row, a finished run's push
    /// or a library item's "Go to chat" made when its conversation
    /// opened, resolved then; nil when the open named none. A
    /// library target that resolves to no message asks for the
    /// end, so the chat already on screen still moves (task 951).
    /// `scrollRequestCount` advances with every ask, so opening
    /// that chat scrolls again; the screen consumes the ask.
    public internal(set) var scrollIntent: ChatScrollIntent?
    public internal(set) var scrollRequestCount = 0
    /// Failed polls in a row. One failure can be a blip on the tailnet, so
    /// the chat goes read-only only after `lostAfterFailures` of them.
    var consecutiveFailures = 0
    /// Persistent failures in a row of the reload after a reconnect, for
    /// the chat they belong to; nil after a successful load, and whenever
    /// the chat goes lost.
    var reloadFailures: ChatReloadFailures?
    /// The compatible version from a watch poll that completed this recovery.
    var authenticatedRecovery: VersionOut?
    /// Whether the app is in the foreground. The watch pauses while it is
    /// not, so a backgrounded app sends no polls.
    var isForegroundActive = true
    /// Whether maxd serves the conversation change route, from its version
    /// answer. An older engine answers that route 404, which must never read
    /// as a chat deleted elsewhere, so the live-update poll waits for this.
    var engineServesChangeToken = false
    /// The change token the open chat last reloaded for. A poll whose token
    /// differs reloads the chat, so a message from another device shows
    /// without a relaunch. Nil until the first poll of a chat, which
    /// reloads once: a change between opening the chat and that poll is
    /// then never swallowed.
    var changeBaseline: ChangeBaseline?
    /// One change poll or catch-up at a time, so two never reload over
    /// each other.
    var changePollInFlight = false
    /// The immediate poll `setForegroundActive(true)` starts, kept so a
    /// test can await the catch-up instead of sleeping.
    var changePollTask: Task<Void, Never>?

    /// How often the watch polls the engine, and how many failed polls in a
    /// row mean it is gone: two polls at this interval notice a loss within
    /// about four seconds, inside the five-second budget, without marking
    /// the chat read-only on one dropped packet.
    static let watchPollInterval: Duration = .seconds(2)
    /// The interval this session's watch sleeps between polls; tests shorten it.
    @ObservationIgnored var watchInterval: Duration = ChatSession.watchPollInterval
    static let lostAfterFailures = 2
    /// How many reloads in a row may fail with an answer from maxd before
    /// the reconnect stops retrying and goes live, which hands the chat to
    /// the roots' normal start.
    static let reloadAttemptLimit = 3
    /// The typed text dictation started from, so partials join onto it.
    var draftBeforeDictation = ""
    /// The draft as dictation last left it; any other text means the owner edited it.
    var lastDictatedDraft = ""

    /// `cacheStore` is where the chat keeps its history for unreachable starts:
    /// the apps pass `ChatCacheStore.inCachesDirectory()`, tests a temporary
    /// directory or nil, so they never touch the owner's cache.
    /// `lastReached` is where the phone keeps when maxd last answered; the
    /// Mac and the tests pass nil, which keeps no last-seen time at all.
    public convenience init(
        client: MaxClient,
        speaker: any ReplySpeaking,
        cacheStore: ChatCacheStore?,
        lastReached: LastReachedStore?
    ) {
        self.init(
            client: client, speaker: speaker, cacheStore: cacheStore, dictation: Dictation(),
            lastReached: lastReached
        )
    }

    /// `dictation` is the live one from the public initializer; tests pass one over a fake capture.
    init(
        client: MaxClient,
        speaker: any ReplySpeaking,
        cacheStore: ChatCacheStore?,
        dictation: Dictation,
        lastReached: LastReachedStore?
    ) {
        self.client = client
        let neverAskStore = NeverAskIndicatorStore.shared
        self.neverAskStore = neverAskStore
        // A session on a replaced client (re-pair, new local
        // token) starts the pill unverified; the same client
        // again keeps its reading (task 937).
        neverAskStore.bind(to: client)
        self.cardImages = CardImageLoader(client: client)
        self.attachmentLoader = AttachmentLoader(client: client)
        self.dictation = dictation
        self.proofFlow = DeviceProofFlow.live(client: client, keyStore: DeviceProofKeyStore())
        self.speaker = speaker
        self.cacheStore = cacheStore
        self.lastReached = lastReached
        self.lastReachedAt = lastReached?.load()
        speaker.onSpeakingChanged = { [weak self] speaking in
            self?.isSpeakingReply = speaking
        }
    }

    /// Records that maxd answered at `at`: the fact the read-only line turns
    /// into "last seen 5 min ago". The stored copy is rewritten when it is
    /// missing or a minute old, not on every poll. A device with no store
    /// keeps nothing: the Mac runs maxd itself and its own screens say why
    /// it is not answering.
    func markReached(at: Date) {
        guard let lastReached else { return }
        lastReachedAt = at
        guard shouldSaveLastReached(stored: lastReached.load(), now: at) else { return }
        lastReached.save(at)
    }

    /// The likely cause of the lost connection the read-only line names, or
    /// nil when there is none to name: maxd answered and only the token or
    /// the API version is wrong, or this device keeps no last-seen time (the
    /// Mac). Pure in `now` so a test can read the same loss at two times.
    public func lostCause(now: Date) -> OfflineCause? {
        guard lastReached != nil, let lastUnreachableReason else { return nil }
        return offlineCause(
            reason: lastUnreachableReason, lastSeenAt: lastReachedAt, now: now
        )
    }

    public var avatarState: AvatarState {
        var snapshot = avatarSnapshot(of: transcript, isConnected: isConnected)
        // voice_live covers a recording dictation as well as a spoken reply (docs/avatar-motion.md).
        snapshot.isVoiceActive = isSpeakingReply || dictation.state == .recording
        return resolveAvatarState(snapshot)
    }

    /// The shared browser stream for the chat's live card and sheet, created
    /// when the card first shows. One model for both views: the card and the
    /// sheet refcount its stream, so closing one never stops the other while
    /// it is still on screen.
    public private(set) var liveBrowserModel: LiveViewModel?

    /// The shared desktop stream for the chat's live card, the mini player
    /// and the viewer, created when the desktop picture first shows. One
    /// model for every view: they refcount its stream, so closing one never
    /// stops another while it is still on screen.
    // Internal set: `ChatSessionLiveWatch.swift` creates it.
    public internal(set) var liveDesktopModel: DesktopLiveViewModel?

    /// The shared browser stream model, creating it on first use. Nil when the
    /// client has no live URL. The model lives with the session, so a new
    /// session after a reconnect never reuses a model bound to the old token.
    public func makeLiveBrowserModel() async -> LiveViewModel? {
        if let liveBrowserModel {
            syncLiveControl(to: liveBrowserModel)
            return liveBrowserModel
        }
        guard let model = await client.makeChatLiveView() else { return nil }
        liveBrowserModel = model
        syncLiveControl(to: model)
        return model
    }

    /// Names the run this chat is following, and whether the engine
    /// takes the owner's input, on a live view model: the chat card's
    /// own model, or the Mac inspector's. Without both, the view shows
    /// no control buttons and sends no input.
    public func syncLiveControl(to model: LiveViewModel) {
        model.controlRunID = runningRunID
        model.helpPending = transcript.hasPendingHelp
        if let engineHasLiveRemoteInput {
            model.remoteInputAvailable = engineHasLiveRemoteInput
        }
    }

    /// The conversation the transcript shows, or nil before the first start.
    public var openConversationID: String? { conversationID }

    /// The engine lists `report_metrics`; off until a check says otherwise.
    public var supportsReportMetrics: Bool { engineInfo?.supports(.reportMetrics) == true }

    /// Whether the chat has nothing to read: the empty prompt's place, and
    /// on the Mac the mascot's, so the two always agree. A chat saved from
    /// an older session keeps its history and shows the retry row instead.
    public var showsEmptyChat: Bool {
        showsChatEmptyState(transcript) && !isReadOnly
    }

    /// Takes over the shared browser stream of the session this one
    /// replaces when maxd is back after a short restart, so an open
    /// browser sheet keeps its stream; returns the model taken over, for
    /// the caller to resume. Only on the same maxd and token; a session
    /// that already has a model keeps its own.
    public func adoptLiveBrowserModel(from previous: ChatSession) -> LiveViewModel? {
        guard liveBrowserModel == nil, let model = previous.liveBrowserModel,
            client.servesSameEndpoint(as: previous.client)
        else { return nil }
        liveBrowserModel = model
        return model
    }

    /// Whether the ask-first switch can change the mode: in a known
    /// conversation, or in a new chat that gets its conversation on the tap.
    public var canSetApprovalMode: Bool { approvalMode != nil || conversationID == nil }

    /// Opens an empty chat with no conversation behind it. The conversation
    /// is created on the first send, so a chat the owner never sends in
    /// never reaches maxd or the drawer.
    ///
    /// The connection stays as the watch last saw it: a new chat while maxd
    /// is unreachable stays offline, and the watch brings it back.
    public func startNewConversation() {
        _ = beginSelection()
        // Nothing loads for a new chat; a load still in flight is stale now.
        isLoading = false
        // The chips belong to the chat being left; their unclaimed
        // uploads are deleted, never carried into the new chat.
        clearPendingAttachments()
        detachReply()
        stopSpeaking()
        editingMessageID = nil
        conversationID = nil
        conversationAllowsSkills = true
        landedOnNewConversation = true
        approvalMode = nil
        approvalModeError = nil
        transcript = .idle(messages: [])
        if connectionState == .live {
            connection = .live
            cacheSavedAt = nil
            lastConnectionError = nil
            lastUnreachableReason = nil
        }
        startWatching()
        followQueuedReplies()
        flushPendingPosts()
    }

    /// The text field's write: a change away from the dictated text clears the dictated flag.
    public func setDraft(_ newValue: String) {
        let previous = draft
        draft = newValue
        draftGeneration += 1
        if newValue != lastDictatedDraft {
            draftIsDictated = false
        }
        skillDraftEdited(previous: previous)
        if newValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            // The owner emptied the composer: recovered text goes with it.
            acknowledgeRecoveredDraft()
        }
    }

    /// Puts text back in the composer, as a reconnect does with the draft
    /// the chat it replaced was holding. A dictated draft stays dictated,
    /// so it is still sent as a dictated message.
    public func restoreDraft(_ text: String, dictated: Bool) {
        draft = text
        draftGeneration += 1
        draftIsDictated = dictated
        lastDictatedDraft = dictated ? text : ""
        markRestoredSkillDraftForReview()
    }

    /// Stops reading the reply aloud and drops what was queued. A
    /// reply still streaming stays silent for the rest of its run;
    /// the next run speaks again.
    public func stopSpeaking() {
        if let speakingRunID {
            silencedRunID = speakingRunID
        }
        speaker.stop()
        speechBuffer = ""
    }

    /// Reads a finished reply aloud from its spoken text, sentence by
    /// sentence, stopping whatever is speaking first. The streaming
    /// buffer is kept: a reply still arriving resumes its own speech
    /// with the next chunk.
    public func readAloud(_ message: ChatMessage, language: String) {
        speaker.stop()
        let spoken = MarkdownRenderCache.spokenText(for: message.text)
        for sentence in speakableSentences(buffer: spoken, isFinal: true).sentences {
            speaker.enqueue(sentence, language: language)
        }
    }

    /// Feeds one run event to the speaker: complete sentences as they stream,
    /// the held-back tail when the run ends, silence when it fails.
    func speak(_ event: RunEvent, language: String, runID: String) {
        guard silencedRunID != runID else {
            speechBuffer = ""
            return
        }
        switch event {
        case .textDelta(let text, let startsTurn):
            // A retry invalidates the unfinished sentence. Leave playback
            // alone: its queue can also contain a finished reply or tool narration.
            if startsTurn { speechBuffer = "" }
            speechBuffer += text
            enqueueSpeakable(language: language, isFinal: false)
        case .toolCall, .approvalRequested, .secretRequested, .helpRequested:
            // The reply pauses for a tool or the owner's decision; what it said so far is complete.
            enqueueSpeakable(language: language, isFinal: true)
        case .done:
            enqueueSpeakable(language: language, isFinal: true)
        case .error:
            speaker.stop()
            speechBuffer = ""
        case .started, .usage, .approvalResolved, .toolStep, .secretResolved, .recoveryStep,
            .stepRefused, .helpResolved:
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

    /// Queues a one-shot reaction for the avatar, such as a goal the owner
    /// just marked done in the goal menu. It plays once through
    /// `reactionFinished(_:)`, like the reactions a run earns.
    public func addReaction(_ reaction: AvatarReaction) {
        transcript.pendingReactions.insert(reaction)
    }

    /// The avatar finished playing a reaction.
    public func reactionFinished(_ state: AvatarState) {
        transcript.pendingReactions = transcript.pendingReactions.filter { $0.state != state }
    }

    /// The open conversation's id, creating it on the first send so a chat
    /// the owner never sends in never reaches maxd.
    ///
    /// Nil when another chat was selected while the conversation was being
    /// created: it belongs to the new chat no longer open, so it is not
    /// adopted, and a failure then is logged instead of shown. The created
    /// conversation is deleted on maxd then, so no empty chat the owner
    /// never sent in stays in the drawer (task 356). A session the root
    /// discarded meanwhile still keeps the chat it created: maxd has that
    /// chat, and the session replacing this one puts the carried draft
    /// into it (task 379), so the discard alone never drops the id.
    func ensureConversationID() async throws -> String? {
        if let conversationID { return conversationID }
        let ticket = continuingTicket()
        // One creation at a time, shared: the first caller starts it and
        // every caller that arrives while it runs joins the same task, so
        // a send racing an approval-mode change creates one conversation.
        let creation: (token: UUID, task: Task<ConversationOut, Error>)
        if let conversationCreation {
            creation = conversationCreation
        } else {
            creation = (
                token: UUID(),
                task: Task { [client] in try await client.createConversation(title: nil) }
            )
            conversationCreation = creation
        }
        let conversation: ConversationOut
        do {
            conversation = try await creation.task.value
        } catch {
            if conversationCreation?.token == creation.token {
                conversationCreation = nil
            }
            guard applies(ticket) else {
                dropStaleLoad("conversation creation", failure: error)
                return nil
            }
            throw error
        }
        if conversationCreation?.token == creation.token {
            conversationCreation = nil
        }
        // Only a newer selection makes the answer stale. The extra discard
        // check in `applies(_:)` is left out on purpose: the created chat is
        // handed over to the replacing session, not thrown away. A caller
        // that joined the creation finds the conversation already adopted
        // by the caller that resumed first; that adoption is its own, so
        // it takes the id instead of reading it as another chat opening.
        guard ticket.generation == selectionGeneration else {
            dropStaleLoad("conversation creation", failure: nil)
            await deleteOrphanConversation(id: conversation.id)
            return nil
        }
        if let conversationID { return conversationID }
        self.conversationID = conversation.id
        // A discarded session shows nothing; its flags die with it.
        if !isDiscarded {
            approvalMode = conversationApprovalMode(conversation)
        }
        return conversation.id
    }
}
