import Foundation

/// Where a conversation came from, mirroring the engine's `ConversationOrigin`:
/// the owner started it, or a scheduled slot created it.
///
/// An unknown value from a newer engine decodes as `.unknown` instead of
/// failing the whole conversation list, so the drawer still opens.
public enum ConversationOrigin: OpenEnum {
    case chat
    case scheduled
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "chat": self = .chat
        case "scheduled": self = .scheduled
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown origin round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .chat: return "chat"
        case .scheduled: return "scheduled"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent an origin this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One conversation, as returned by the conversation routes.
///
/// `displayTitle`, `lastMessageAt`, `preview` and `approvalMode` are optional because
/// the engine sends them from the conversation-list release onward: an older maxd
/// can omit them, and the chat falls back to `title`. `titleKind` is required;
/// an older engine without it must not show a system label as owner text.
public struct ConversationOut: Codable, Equatable, Sendable {
    public var id: String
    public var title: String?
    public var createdAt: String
    /// The title to show: the stored title, the first user message's first line, or "New chat".
    public var displayTitle: String?
    /// The last message time, or the creation time when there are no messages.
    public var lastMessageAt: String?
    /// The last message as one line, at most 120 characters.
    public var preview: String?
    public var previewKind: EngineMessageKind?
    public var pinned: Bool?
    /// How risky actions run in this conversation: `full_auto` or `ask_risky`.
    public var approvalMode: String?
    /// `chat` for the owner's own conversations, `scheduled` for a scheduled
    /// run's. A cold connect opens the newest `chat` one.
    public var origin: ConversationOrigin
    public var titleKind: ConversationTitleKind

    public init(
        id: String,
        title: String?,
        createdAt: String,
        displayTitle: String?,
        lastMessageAt: String?,
        preview: String?,
        approvalMode: String?,
        origin: ConversationOrigin,
        titleKind: ConversationTitleKind
    ) {
        self.id = id
        self.title = title
        self.createdAt = createdAt
        self.displayTitle = displayTitle
        self.lastMessageAt = lastMessageAt
        self.preview = preview
        self.approvalMode = approvalMode
        self.origin = origin
        self.titleKind = titleKind
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case createdAt = "created_at"
        case displayTitle = "display_title"
        case lastMessageAt = "last_message_at"
        case preview
        case previewKind = "preview_kind"
        case pinned
        case approvalMode = "approval_mode"
        case origin
        case titleKind = "title_kind"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        guard let rawKind = try container.decodeIfPresent(String.self, forKey: .titleKind) else {
            throw ConversationTitleError.missingKind
        }
        let titleKind = ConversationTitleKind(rawValue: rawKind)
        self.init(
            id: try container.decode(String.self, forKey: .id),
            title: try container.decodeIfPresent(String.self, forKey: .title),
            createdAt: try container.decode(String.self, forKey: .createdAt),
            displayTitle: try container.decodeIfPresent(String.self, forKey: .displayTitle),
            lastMessageAt: try container.decodeIfPresent(String.self, forKey: .lastMessageAt),
            preview: try container.decodeIfPresent(String.self, forKey: .preview),
            approvalMode: try container.decodeIfPresent(String.self, forKey: .approvalMode),
            origin: try container.decode(ConversationOrigin.self, forKey: .origin),
            titleKind: titleKind
        )
        previewKind = try container.decodeIfPresent(EngineMessageKind.self, forKey: .previewKind)
        pinned = try container.decodeIfPresent(Bool.self, forKey: .pinned)
    }
}

/// One conversation's change token, as returned by
/// `GET /v1/conversations/{id}/change`. Opaque: the chat records it and
/// reloads when a later token differs, so a message, a claim or a
/// finish on another device shows within one watch poll.
public struct ConversationChangeOut: Codable, Equatable, Sendable {
    public var changeToken: String

    public init(changeToken: String) {
        self.changeToken = changeToken
    }

    enum CodingKeys: String, CodingKey {
        case changeToken = "change_token"
    }
}

/// One result card on a rich reply (docs/rich-replies.md).
public struct CardOut: Codable, Equatable, Sendable {
    public var title: String
    public var subtitle: String
    public var price: String
    public var url: String
    /// The price before a discount, drawn struck through (task 641). Absent
    /// from an older engine and from a card without a discount.
    public var originalPrice: String?
    /// The card's fetched picture, or nil when none could be had; an
    /// older engine sends no field at all. Open and optional: a
    /// malformed image degrades to the letter tile, never to a failed
    /// transcript.
    public var image: CardImageOut?

    public init(
        title: String, subtitle: String, price: String, url: String,
        originalPrice: String? = nil, image: CardImageOut? = nil
    ) {
        self.title = title
        self.subtitle = subtitle
        self.price = price
        self.url = url
        self.originalPrice = originalPrice
        self.image = image
    }

    enum CodingKeys: String, CodingKey {
        case title, subtitle, price, url, image
        case originalPrice = "original_price"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        title = try container.decode(String.self, forKey: .title)
        subtitle = try container.decode(String.self, forKey: .subtitle)
        price = try container.decode(String.self, forKey: .price)
        url = try container.decode(String.self, forKey: .url)
        originalPrice = try container.decodeIfPresent(String.self, forKey: .originalPrice)
        image = try? container.decodeIfPresent(CardImageOut.self, forKey: .image)
    }
}

/// One choice of a question item.
public struct QuestionOptionOut: Codable, Equatable, Sendable {
    /// The option's stable id, "1" to "4"; the Mac number keys use it.
    public var id: String
    public var label: String
    /// One line on what choosing this option leads to; empty when unnamed.
    public var description: String

    public init(id: String, label: String, description: String) {
        self.id = id
        self.label = label
        self.description = description
    }
}

/// One typed item on a message. v1 carries card lists, a question and mail cards; a later
/// type joins this model with its own optional payload, and an unknown type
/// decodes to an item with no payload and is dropped by the mapper.
public struct MessageItemOut: Codable, Equatable, Sendable {
    public var id: String
    public var type: String
    public var fallback: String
    public var cards: [CardOut]?
    public var question: String?
    public var options: [QuestionOptionOut]?
    /// `mail_draft` and `mail_reply` (task 612): the mail's subject.
    public var subject: String?
    /// `mail_draft`: the draft's recipients.
    public var to: [String]?
    /// `mail_draft`: the start of the draft's text.
    public var preview: String?
    /// `mail_reply`: who sent the reply.
    public var sender: String?
    /// `mail_draft` and `mail_reply`: the mail's Message-ID, without angle
    /// brackets; absent on a draft Mail did not list in time.
    public var messageID: String?
    /// `office_file` (task 865): the file's name.
    public var name: String?
    /// `office_file`: `docx`, `xlsx` or `pptx`; a value this build does
    /// not know drops the card to the fallback words.
    public var format: String?
    /// `office_file`: `created`, `edited` or `appended`.
    public var action: String?
    /// `office_file`: the engine's one-line description of the file.
    public var summary: String?
    /// `office_file`: the file's size on the Mac, when known.
    public var sizeBytes: Int?
    /// `office_file`: the file's place on the Mac, shortened to `~/...`
    /// under the owner's home. Display text only: it may be escaped or
    /// shortened, so nothing may act on it (task 889).
    public var path: String?
    /// `office_file`: the exact absolute path the engine verified for
    /// this card; the only path Open, Show in Finder and Copy path may
    /// use. Absent or empty on a legacy card, whose buttons stay
    /// disabled.
    public var openPath: String?

    public init(
        id: String,
        type: String,
        fallback: String,
        cards: [CardOut]? = nil,
        question: String? = nil,
        options: [QuestionOptionOut]? = nil,
        subject: String? = nil,
        to: [String]? = nil,
        preview: String? = nil,
        sender: String? = nil,
        messageID: String? = nil,
        name: String? = nil,
        format: String? = nil,
        action: String? = nil,
        summary: String? = nil,
        sizeBytes: Int? = nil,
        path: String? = nil,
        openPath: String? = nil
    ) {
        self.id = id
        self.type = type
        self.fallback = fallback
        self.cards = cards
        self.question = question
        self.options = options
        self.subject = subject
        self.to = to
        self.preview = preview
        self.sender = sender
        self.messageID = messageID
        self.name = name
        self.format = format
        self.action = action
        self.summary = summary
        self.sizeBytes = sizeBytes
        self.path = path
        self.openPath = openPath
    }

    enum CodingKeys: String, CodingKey {
        case id, type, fallback, cards, question, options, subject, to, preview, sender
        case name, format, action, summary, path
        case messageID = "message_id"
        case sizeBytes = "size_bytes"
        case openPath = "open_path"
    }
}

/// A pending review reference, intentionally without its instructions or digest.
public struct SkillProposalReferenceOut: Codable, Equatable, Sendable {
    public var proposalID: String

    enum CodingKeys: String, CodingKey {
        case proposalID = "proposal_id"
    }
}

/// The phone's approximate location on one owner turn (task 460),
/// rounded to two decimals before it is sent or stored.
public struct TurnLocation: Codable, Equatable, Hashable, Sendable {
    public var latitude: Double
    public var longitude: Double
    public var accuracyM: Double?

    enum CodingKeys: String, CodingKey {
        case latitude, longitude
        case accuracyM = "accuracy_m"
    }

    public init(latitude: Double, longitude: Double, accuracyM: Double? = nil) {
        self.latitude = (latitude * 100).rounded() / 100
        self.longitude = (longitude * 100).rounded() / 100
        self.accuracyM = accuracyM.map { $0.rounded() }
    }

    /// The chip's words: the rounded coordinates, nothing more precise.
    public var chipText: String {
        String(format: "%.2f, %.2f", locale: Locale(identifier: "en_US_POSIX"), latitude, longitude)
    }
}

/// One message, as returned by the message routes.
///
/// `failure` is set on the owner's message when its run ended in error before
/// an assistant message was stored.
public struct MessageOut: Codable, Equatable, Sendable {
    public var id: String
    public var conversationID: String
    public var role: String
    public var text: String
    public var createdAt: String
    public var failure: MessageFailureOut?
    public var textKind: EngineMessageKind?
    public var runID: String?
    public var runState: ChatRunState?
    /// The typed items envelope. Both are absent on a plain text message.
    public var itemsSchema: Int?
    public var items: [MessageItemOut]?
    public var skillProposal: SkillProposalReferenceOut?
    /// `scheduled_event` on a scheduled run's user turn in its home chat
    /// (task 567), absent on every other message and from an older engine.
    /// An open field: a kind this build does not know decodes as
    /// `.unknown` and the message reads as it does today.
    public var kind: MessageKind?
    /// The files this message carries: the owner's uploads (task 574)
    /// and the pictures Max drew for a reply (task 623). Absent from
    /// an older engine, which decodes as none; a malformed element is
    /// dropped rather than failing the message, so one bad file
    /// never hides the words beside it. Always encoded, so the chat
    /// cache round-trips them.
    public var attachments: [MessageAttachmentOut] = []
    /// What the owner replied to (`docs/rich-replies.md`, "API"), resolved
    /// by the engine; absent on a message that is not a reply and from an
    /// engine without replies.
    public var replyTo: ReplyToOut?
    /// The approximate location this turn carried (task 460), absent on
    /// every message sent without one and from an older engine.
    public var location: TurnLocation?

    public init(
        id: String,
        conversationID: String,
        role: String,
        text: String,
        createdAt: String,
        failure: MessageFailureOut?,
        attachments: [MessageAttachmentOut] = []
    ) {
        self.id = id
        self.conversationID = conversationID
        self.role = role
        self.text = text
        self.createdAt = createdAt
        self.failure = failure
        self.attachments = attachments
    }

    enum CodingKeys: String, CodingKey {
        case id
        case conversationID = "conversation_id"
        case role
        case text
        case createdAt = "created_at"
        case failure
        case textKind = "text_kind"
        case runID = "run_id"
        case runState = "run_state"
        case itemsSchema = "items_schema"
        case items
        case skillProposal = "skill_proposal"
        case kind
        case attachments
        case replyTo = "reply_to"
        case location
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        conversationID = try container.decode(String.self, forKey: .conversationID)
        role = try container.decode(String.self, forKey: .role)
        text = try container.decode(String.self, forKey: .text)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        failure = try container.decodeIfPresent(MessageFailureOut.self, forKey: .failure)
        textKind = try container.decodeIfPresent(EngineMessageKind.self, forKey: .textKind)
        runID = try container.decodeIfPresent(String.self, forKey: .runID)
        runState = try container.decodeIfPresent(ChatRunState.self, forKey: .runState)
        itemsSchema = try container.decodeIfPresent(Int.self, forKey: .itemsSchema)
        items = try container.decodeIfPresent([MessageItemOut].self, forKey: .items)
        skillProposal = try container.decodeIfPresent(
            SkillProposalReferenceOut.self, forKey: .skillProposal
        )
        kind = try container.decodeIfPresent(MessageKind.self, forKey: .kind)
        replyTo = try container.decodeIfPresent(ReplyToOut.self, forKey: .replyTo)
        location = try container.decodeIfPresent(TurnLocation.self, forKey: .location)
        // Lossy on purpose: an absent field is no attachments, and a
        // malformed element (or a field that is not a list at all)
        // drops out instead of failing the whole message.
        if let lossy = try? container.decodeIfPresent(
            [LossyMessageAttachment].self, forKey: .attachments
        ) {
            attachments = lossy.compactMap(\.value)
        } else {
            attachments = []
        }
    }
}

/// One attachment element read lossily: nil when the element does
/// not decode, so its message still does. The wrapper never throws,
/// which is what lets the enclosing list move past a bad element.
private struct LossyMessageAttachment: Decodable {
    var value: MessageAttachmentOut?

    init(from decoder: Decoder) {
        value = try? MessageAttachmentOut(from: decoder)
    }
}

/// The run started by posting a message.
///
/// An unknown state from a newer engine decodes as `.unknown` instead of
/// failing the reply, so the chat still shows the message.
public enum ChatRunState: OpenEnum, Hashable {
    case queued, running, done, error
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "queued": self = .queued
        case "running": self = .running
        case "done": self = .done
        case "error": self = .error
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown state round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .queued: return "queued"
        case .running: return "running"
        case .done: return "done"
        case .error: return "error"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a state this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }

    /// Whether a reply for this run may still be coming, so the chat follows
    /// its run. A state from a newer engine counts like `.running`: it can
    /// name a run that is still going, and the stream ends on `done` or
    /// `error` either way.
    public var isUnfinished: Bool {
        switch self {
        case .queued, .running, .unknown: return true
        case .done, .error: return false
        }
    }
}

public struct CreatedRun: Codable, Equatable, Sendable {
    public var runID: String
    public var runState: ChatRunState?

    public init(runID: String) {
        self.runID = runID
    }

    enum CodingKeys: String, CodingKey {
        case runID = "run_id"
        case runState = "run_state"
    }
}

/// The engine and API versions.
public struct VersionOut: Codable, Equatable, Sendable {
    public var apiVersion: Int
    public var engineVersion: String
    /// The installed engine's build id; absent from older engines and null in a development checkout.
    public var engineBuild: String?
    /// Whether the engine queues messages sent while a reply is running.
    public var chatQueue: Bool?
    public var supportsSkills: Bool { features?.contains("skills") == true }
    /// Legacy push hint: older engines used APNs configuration, or omitted it.
    public var pushAvailable: Bool?
    /// This engine installed a push notifier for the current process.
    public var pushNotifierRunning: Bool?
    /// Prefer the running signal; nil from an engine that reported neither.
    public var effectivePushAvailable: Bool? { pushNotifierRunning ?? pushAvailable }
    /// Whether this engine serves IDENTITY.md beside Soul and Memory:
    /// nil from an older engine, which the profile then never asks for
    /// the identity document (task 540).
    public var identityFile: Bool?
    /// The optional route families this engine has, in its own words. Absent
    /// from an engine that predates the list, where every one of them is off.
    public var features: [String]?
    /// The composer attachment limits, set when `features` lists
    /// `attachments` (task 574); nil from an engine without them.
    public var attachmentLimits: AttachmentLimitsOut?
    public var goalHierarchy: Bool?
    /// Whether the message POST and PUT take `source` (task 691). Nil
    /// from an older engine, which refuses the field, so a send then
    /// leaves it out.
    public var messageSource: Bool?
    /// Whether a schedule create takes the client's intent `id` (task 761);
    /// nil from an engine that predates it, which refuses the field.
    public var scheduleCreateID: Bool?

    public init(apiVersion: Int, engineVersion: String) {
        self.apiVersion = apiVersion
        self.engineVersion = engineVersion
    }

    /// Decoded by hand for one field: `attachmentLimits` is lossy,
    /// so a malformed limits object from a newer or broken engine
    /// reads as nil (the composer falls back to its own limits)
    /// instead of failing the whole version answer, which every
    /// connect depends on. Encoding stays synthesized.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        apiVersion = try container.decode(Int.self, forKey: .apiVersion)
        engineVersion = try container.decode(String.self, forKey: .engineVersion)
        engineBuild = try container.decodeIfPresent(String.self, forKey: .engineBuild)
        chatQueue = try container.decodeIfPresent(Bool.self, forKey: .chatQueue)
        pushAvailable = try container.decodeIfPresent(Bool.self, forKey: .pushAvailable)
        pushNotifierRunning = try container.decodeIfPresent(Bool.self, forKey: .pushNotifierRunning)
        identityFile = try container.decodeIfPresent(Bool.self, forKey: .identityFile)
        features = try container.decodeIfPresent([String].self, forKey: .features)
        attachmentLimits = try? container.decodeIfPresent(
            AttachmentLimitsOut.self, forKey: .attachmentLimits
        )
        goalHierarchy = try container.decodeIfPresent(Bool.self, forKey: .goalHierarchy)
        messageSource = try container.decodeIfPresent(Bool.self, forKey: .messageSource)
        scheduleCreateID = try container.decodeIfPresent(Bool.self, forKey: .scheduleCreateID)
    }

    /// Whether the engine lists one optional capability.
    public func supports(_ feature: EngineFeature) -> Bool {
        features?.contains(feature.rawValue) == true
    }

    enum CodingKeys: String, CodingKey {
        case apiVersion = "api_version"
        case engineVersion = "engine_version"
        case engineBuild = "engine_build"
        case chatQueue = "chat_queue"
        case pushAvailable = "push_available"
        case pushNotifierRunning = "push_notifier_running"
        case identityFile = "identity_file"
        case features
        case attachmentLimits = "attachment_limits"
        case goalHierarchy = "goal_hierarchy"
        case messageSource = "message_source"
        case scheduleCreateID = "schedule_create_id"
    }
}

/// One optional route family an engine may list in `GET /v1/version`.
///
/// An app reaches the route behind a feature only when the engine lists it, so
/// a Mac whose Max has not updated yet simply does not offer the action. An
/// unknown name is skipped: a newer engine may list more than this build knows.
public enum EngineFeature: String, Sendable, CaseIterable {
    /// Editing a sent message and asking for another answer: the
    /// `…/messages/{id}/edit` and `…/regenerate` routes.
    case messageEdit = "message_edit"
    /// Message draft card actions: `POST /v1/message-drafts/{draft_id}/send`,
    /// `PUT` and `DELETE /v1/message-drafts/{draft_id}` (task 866).
    case messageDrafts = "message_drafts"
    /// Stored message attachments: the `PUT`/`GET`/`DELETE
    /// …/attachments/{id}` routes, `attachment_ids` on a posted message,
    /// and the `attachments` rows a message carries, drawn pictures
    /// included. The chat fetches a picture's bytes (task 623) and the
    /// composer offers attaching (task 574) only when this name is
    /// listed; the version answer then carries the limits.
    case attachments = "attachments"
    /// Polling `GET /v1/conversations/{id}/change` for messages posted from
    /// another device; absent from older engines, which the live-update
    /// poll then leaves alone.
    case conversationChange = "conversation_change"
    case conversationPinning = "conversation_pinning"
    /// A schedule's runs append to its home chat: messages carry
    /// `kind`, schedules carry `conversation_id`, and the chat list
    /// holds the home chat once (tasks 565-567).
    case scheduleHomeChat = "schedule_home_chat"
    /// Optional Claude model and effort writes on the local Mac.
    case claudeModelChoice = "claude_model_choice"
    /// The phone-writable Claude choice: `GET`/`PUT /v1/settings/claude-choice`,
    /// limited to `claude_model` and `claude_effort` (task 629).
    case claudeChoicePhone = "claude_choice_phone"
    /// Provider model lists: `GET /v1/providers/{id}/models`, behind the
    /// Claude model picker (task 629). An engine before it lists no
    /// `provider_models`, so the pane keeps its text field.
    case providerModels = "provider_models"
    /// Importing the owner's Chrome sign-ins and opening an ordinary
    /// sign-in window: the `v1/browser/import-chrome` and
    /// `v1/browser/sign-in-window` routes.
    case chromeSignInImport = "chrome_sign_in_import"
    /// The owner clicks and types into a held run's page from the live
    /// view: the take-control, finish-step and input messages on the
    /// live socket.
    case liveRemoteInput = "live_remote_input"
    /// The scheduler-wide hold: `GET` and `PUT /v1/schedules/hold`, and
    /// the Schedules screen's pause-all switch. An engine before it
    /// lists no `scheduler_hold`, so the app sends no request and the
    /// contract's 404 probe is not needed (task 448 review, item 3).
    case schedulerHold = "scheduler_hold"
    case dailyIdeaNotifications = "daily_idea_notifications"
    /// The owner's data: Settings → Privacy's `GET /v1/privacy`,
    /// `GET /v1/privacy/export` and `POST /v1/privacy/erase` routes.
    case dataExport = "data_export"
    /// Resuming a cut-off run: `POST /v1/runs/{run_id}/resume`, behind
    /// the chat's Resume button. An engine before it lists no
    /// `run_resume`, so the button never shows and the route is never
    /// probed with a 404 (task 346).
    case runResume = "run_resume"
    /// Teaching a browser action: `GET /v1/browser-teach` and its start,
    /// stop, discard and save posts. Listed only when the engine enables
    /// teaching, so the panel and every request wait for it (PR #530).
    case browserTeach = "browser_teach"
    /// A card's fetched picture: `GET /v1/media/{media_id}`. The app
    /// asks for a picture only when the engine lists it, so a card
    /// from a newer engine draws its letter tile on an older one
    /// (task 626).
    case cardMedia = "card_media"
    /// The run sheet's steps: `GET /v1/runs/{id}/steps` (task 539).
    case activityRunSteps = "activity_run_steps"
    /// Asking for Calendar or Reminders access from Mac setup:
    /// `POST /v1/permissions/request`, on the Mac listener only (task 440).
    case permissionRequest = "permission_request"
    /// Asking for every other grant (Accessibility, Screen Recording,
    /// Input Monitoring, Contacts, Automation) through the same route:
    /// an engine before it accepts only Calendar and Reminders there, so
    /// the Mac app opens System Settings instead of asking (task 870).
    case permissionRequestAll = "permission_request_all"
    /// The library listing: `GET /v1/library`, the files the owner sent
    /// and Max wrote, behind the Library tab (task 572).
    case library = "library"
    /// Library items carry title/size/duration (task 871).
    case libraryMetadata = "library_metadata"
    /// A library picture's downscaled thumbnail:
    /// `GET /v1/attachments/{id}/thumbnail`. The grid asks only when
    /// this name is listed and reads the original otherwise, so an
    /// engine before the route is never probed with it (task 871).
    case libraryThumbnails = "library_thumbnails"
    /// A schedule's Run now and run history (task 541):
    /// `POST /v1/schedules/{id}/run` and `GET /v1/schedules/{id}/runs`.
    case scheduleRunNow = "schedule_run_now"
    /// The location opt-in and the location a message may carry:
    /// `GET` and `PUT /v1/turn-location`, and the `location` field on a
    /// sent message (task 460). An engine before it refuses that field,
    /// so the phone attaches nothing until this name is listed.
    case turnLocation = "turn_location"
    /// What waits on the owner: `GET /v1/needs-you`, behind the Needs you
    /// list (task 334).
    case needsYou = "needs_you"
    /// The Privacy screen's Chrome history tick and manual import:
    /// the `…/privacy/chrome-history` routes (task 678).
    case chromeHistory = "chrome_history"
    /// The push switches: `GET /v1/push-preferences` and `PUT
    /// /v1/push-preferences/{kind}`, behind the Notifications pane (task 334).
    case pushPreferences = "push_preferences"
    /// Per-site Web rules: the card's always-allow offer and
    /// `DELETE /v1/policy/site-rules/{scheme}/{host}` (task 246).
    case alwaysAllowSite = "always_allow_site"
    /// Live Activity token routes (task 617).
    case liveActivity = "live_activity"
    /// The recent MEMORY.md changes: `GET /v1/memory-changes`, behind
    /// the Recent changes list (task 545).
    case memoryChanges = "memory_changes"
    /// The feed prompt card: `GET`/`PUT /v1/feed/prompt` and
    /// `POST /v1/feed/generate` (task 659). An engine before it lists
    /// no `feed_generate`, so the card never shows.
    case feedGenerate = "feed_generate"
    /// The Never ask switch: `PATCH /v1/policy/never-ask` and the
    /// `never_ask` field on `GET /v1/policy` (task 830). An engine
    /// before it has no route, so the switch never shows.
    case neverAsk = "never_ask"
    /// Problem reports may carry typed MetricKit summaries (`app_metrics`)
    /// and `timing` chat_open events (task 838). An engine before it
    /// refuses both, so the app strips them until this is listed.
    case reportMetrics = "report_metrics"
}

/// The engine health check.
public struct HealthOut: Codable, Equatable, Sendable {
    public var status: String

    public init(status: String) {
        self.status = status
    }
}

/// The final decision on one approval, not the end of the run itself.
///
/// An unknown resolution from a newer engine decodes as `.unknown`
/// instead of breaking the run-event stream.
public enum ApprovalResolution: OpenEnum {
    case allowed
    case denied
    case expired
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "allowed": self = .allowed
        case "denied": self = .denied
        case "expired": self = .expired
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown resolution round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .allowed: return "allowed"
        case .denied: return "denied"
        case .expired: return "expired"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a resolution this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Where one approval stands, mirroring the engine's `ApprovalStatus`.
///
/// An unknown status from a newer engine decodes as `.unknown` instead
/// of dropping the whole approvals list.
public enum ApprovalStatus: OpenEnum {
    case pending
    case allowed
    case denied
    case expired
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "pending": self = .pending
        case "allowed": self = .allowed
        case "denied": self = .denied
        case "expired": self = .expired
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown status round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .pending: return "pending"
        case .allowed: return "allowed"
        case .denied: return "denied"
        case .expired: return "expired"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a status this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

extension ApprovalStatus {
    /// The status a resolution leaves an approval in.
    public init(_ resolution: ApprovalResolution) {
        switch resolution {
        case .allowed: self = .allowed
        case .denied: self = .denied
        case .expired: self = .expired
        case .unknown(let raw): self = .unknown(raw)
        }
    }
}
