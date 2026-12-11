import Foundation

/// Where a conversation came from, mirroring the engine's `ConversationOrigin`:
/// the owner started it, or a scheduled slot created it. Required on the wire:
/// the apps and the engine ship together, so an unknown or missing origin is a
/// decoding error, not a chat.
public enum ConversationOrigin: String, Codable, Equatable, Sendable {
    case chat
    case scheduled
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
        case approvalMode = "approval_mode"
        case origin
        case titleKind = "title_kind"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        guard let rawKind = try container.decodeIfPresent(String.self, forKey: .titleKind) else {
            throw ConversationTitleError.missingKind
        }
        guard let titleKind = ConversationTitleKind(rawValue: rawKind) else {
            throw ConversationTitleError.unknownKind(rawKind)
        }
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

/// One message, as returned by the message routes.
///
/// `failure` is set on the owner's message when its run ended in error before
/// an assistant message was stored.
/// One result card on a rich reply (docs/rich-replies.md).
public struct CardOut: Codable, Equatable, Sendable {
    public var title: String
    public var subtitle: String
    public var price: String
    public var url: String

    public init(title: String, subtitle: String, price: String, url: String) {
        self.title = title
        self.subtitle = subtitle
        self.price = price
        self.url = url
    }
}

/// One typed item on a message. v1 carries card lists; a later type joins
/// this model with its own optional payload, and an unknown type decodes to
/// an item with no payload and is dropped by the mapper.
public struct MessageItemOut: Codable, Equatable, Sendable {
    public var id: String
    public var type: String
    public var fallback: String
    public var cards: [CardOut]?

    public init(id: String, type: String, fallback: String, cards: [CardOut]? = nil) {
        self.id = id
        self.type = type
        self.fallback = fallback
        self.cards = cards
    }
}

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

    public init(
        id: String,
        conversationID: String,
        role: String,
        text: String,
        createdAt: String,
        failure: MessageFailureOut?
    ) {
        self.id = id
        self.conversationID = conversationID
        self.role = role
        self.text = text
        self.createdAt = createdAt
        self.failure = failure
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
    }
}

/// The run started by posting a message.
public enum ChatRunState: String, Codable, Hashable, Sendable {
    case queued, running, done, error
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
    public var chatQueue: Bool?
    /// Whether the engine serves `GET /v1/conversations/{id}/change`; absent
    /// from older engines, which the live-update poll then leaves alone.
    public var conversationChange: Bool?

    public init(apiVersion: Int, engineVersion: String) {
        self.apiVersion = apiVersion
        self.engineVersion = engineVersion
    }

    enum CodingKeys: String, CodingKey {
        case apiVersion = "api_version"
        case engineVersion = "engine_version"
        case engineBuild = "engine_build"
        case chatQueue = "chat_queue"
        case conversationChange = "conversation_change"
    }
}

/// The engine health check.
public struct HealthOut: Codable, Equatable, Sendable {
    public var status: String

    public init(status: String) {
        self.status = status
    }
}

/// The final decision on one approval, not the end of the run itself.
public enum ApprovalResolution: String, Codable, Equatable, Sendable {
    case allowed
    case denied
    case expired
}

/// Where one approval stands, mirroring the engine's `ApprovalStatus`.
public enum ApprovalStatus: String, Codable, Equatable, Sendable {
    case pending
    case allowed
    case denied
    case expired
}

extension ApprovalStatus {
    /// The status a resolution leaves an approval in.
    public init(_ resolution: ApprovalResolution) {
        switch resolution {
        case .allowed: self = .allowed
        case .denied: self = .denied
        case .expired: self = .expired
        }
    }
}

/// One run event payload, decoded on its `type` field.
///
/// The wire names are `text_delta`, `tool_call`, `usage`, `done`, `error`,
/// `approval_requested` and `approval_resolved`. An unknown event type
/// throws, so the stream can skip it; an unknown approval category decodes
/// as `.unknown` instead of failing.
public enum RunEvent: Equatable, Sendable {
    case started
    case textDelta(String)
    case toolCall(id: String, name: String, argumentsJSON: String?)
    case usage(inputTokens: Int?, outputTokens: Int?)
    case done
    case error(code: RunErrorCode, message: String, detail: RunErrorDetail?)
    case approvalRequested(ApprovalRequestedEvent)
    case approvalResolved(id: String, status: ApprovalResolution)
}

extension RunEvent {
    /// Whether the event ends the run: no more events follow `done` or `error`.
    public var isTerminal: Bool {
        switch self {
        case .done, .error: return true
        case .started, .textDelta, .toolCall, .usage, .approvalRequested, .approvalResolved: return false
        }
    }
}

/// Thrown when a run event payload does not match the published schema.
public enum RunEventDecodingError: Error, Equatable {
    case unknownType(String)
    case unknownApprovalResolution(String)
    case missingField(String)
}

extension RunEvent: Decodable {
    enum CodingKeys: String, CodingKey {
        case type
        case text
        case id
        case name
        case argumentsJSON = "arguments_json"
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
        case code
        case message
        case errorDetail = "error_detail"
        case approvalID = "approval_id"
        case category
        case categories
        case summary
        case titleKey = "title_key"
        case titleArgs = "title_args"
        case icon
        case details
        case status
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let type = try container.decode(String.self, forKey: .type)
        switch type {
        case "started":
            self = .started
        case "text_delta":
            let text = try container.decode(String.self, forKey: .text)
            self = .textDelta(text)
        case "tool_call":
            let id = try container.decode(String.self, forKey: .id)
            let name = try container.decode(String.self, forKey: .name)
            let argumentsJSON = try container.decodeIfPresent(String.self, forKey: .argumentsJSON)
            self = .toolCall(id: id, name: name, argumentsJSON: argumentsJSON)
        case "usage":
            let input = try container.decodeIfPresent(Int.self, forKey: .inputTokens)
            let output = try container.decodeIfPresent(Int.self, forKey: .outputTokens)
            self = .usage(inputTokens: input, outputTokens: output)
        case "done":
            self = .done
        case "error":
            let code = try container.decode(RunErrorCode.self, forKey: .code)
            let message = try container.decode(String.self, forKey: .message)
            let detail = try container.decodeIfPresent(RunErrorDetail.self, forKey: .errorDetail)
            self = .error(code: code, message: message, detail: detail)
        case "approval_requested":
            let id = try container.decode(String.self, forKey: .approvalID)
            let raw = try container.decode(String.self, forKey: .category)
            let category = ApprovalCategory(rawValue: raw)
            // Every category the approval covers; absent or empty from an
            // older engine reads as the single category. An unknown value
            // decodes as `.unknown`, like the single category.
            let categories = try container.decodeIfPresent(
                [ApprovalCategory].self, forKey: .categories
            )
            let summary = try container.decode(String.self, forKey: .summary)
            self = .approvalRequested(
                ApprovalRequestedEvent(
                    id: id,
                    category: category,
                    categories: categories.flatMap { $0.isEmpty ? nil : $0 } ?? [category],
                    summary: summary,
                    titleKey: try container.decodeIfPresent(
                        ApprovalTitleKey.self, forKey: .titleKey
                    ),
                    titleArgs: try container.decodeIfPresent(
                        ApprovalTitleArgs.self, forKey: .titleArgs
                    ) ?? ApprovalTitleArgs(),
                    icon: try container.decodeIfPresent(ApprovalIcon.self, forKey: .icon),
                    details: try container.decodeIfPresent(
                        [ApprovalDetail].self, forKey: .details
                    ) ?? []
                )
            )
        case "approval_resolved":
            let id = try container.decode(String.self, forKey: .approvalID)
            let raw = try container.decode(String.self, forKey: .status)
            guard let status = ApprovalResolution(rawValue: raw) else {
                throw RunEventDecodingError.unknownApprovalResolution(raw)
            }
            self = .approvalResolved(id: id, status: status)
        default:
            throw RunEventDecodingError.unknownType(type)
        }
    }
}
