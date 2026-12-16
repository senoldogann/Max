import Foundation

/// One run event payload, decoded on its `type` field.
///
/// The wire names are `text_delta`, `tool_call`, `usage`, `done`, `error`,
/// `approval_requested`, `approval_resolved`, `tool_step`, `step_refused`,
/// `secret_requested`, `secret_resolved`, `help_requested` and
/// `help_resolved`. An unknown event type
/// throws, so the stream can skip it; an unknown approval category,
/// resolution or refusal reason decodes as `.unknown` instead of failing.
public enum RunEvent: Equatable, Sendable {
    case started
    case textDelta(String, startsTurn: Bool = false)
    case toolCall(id: String, name: String, argumentsJSON: String?)
    case recoveryStep(id: String, channel: String, failed: Bool)
    case usage(inputTokens: Int?, outputTokens: Int?)
    case done
    case error(code: RunErrorCode, message: String, detail: RunErrorDetail?)
    case approvalRequested(ApprovalRequestedEvent)
    case approvalResolved(id: String, status: ApprovalResolution)
    case toolStep(ToolStep)
    /// A step refused before any approval card existed (task 387).
    case stepRefused(StepRefusedEvent)
    case secretRequested(SecretRequestedEvent)
    /// The card settled; `entryRef` is the opaque vault ref once saved.
    /// The value itself is never in an event.
    case secretResolved(id: String, status: SecretRequestStatus, entryRef: String?)
    /// The run paused at a step only the owner may pass (task 249).
    case helpRequested(HelpRequestedEvent)
    case helpResolved(id: String, status: HelpStatus)
}

extension RunEvent {
    /// Whether the event ends the run: no more events follow `done` or `error`.
    public var isTerminal: Bool {
        switch self {
        case .done, .error: return true
        case .started, .textDelta, .toolCall, .recoveryStep, .usage, .approvalRequested,
            .approvalResolved, .toolStep, .stepRefused, .secretRequested, .secretResolved,
            .helpRequested, .helpResolved:
            return false
        }
    }
}

/// Thrown when a run event payload does not match the published schema.
public enum RunEventDecodingError: Error, Equatable {
    case unknownType(String)
}

extension RunEvent: Decodable {
    enum CodingKeys: String, CodingKey {
        case type
        case text
        case startsTurn = "starts_turn"
        case id
        case name
        case argumentsJSON = "arguments_json"
        case inputTokens = "input_tokens"
        case outputTokens = "output_tokens"
        case code
        case message
        case errorDetail = "error_detail"
        case resetsAt = "resets_at"
        case approvalID = "approval_id"
        case category
        case categories
        case summary
        case titleKey = "title_key"
        case titleArgs = "title_args"
        case icon
        case details
        case fullText = "full_text"
        case scopeOffered = "scope_offered"
        case askReason = "ask_reason"
        case alwaysAllowSite = "always_allow_site"
        case status
        case requestID = "request_id"
        case label
        case reason
        case site
        case kind
        case entryRef = "entry_ref"
        case channel
        case failed
        case tool
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let type = try container.decode(String.self, forKey: .type)
        switch type {
        case "started":
            self = .started
        case "text_delta":
            let text = try container.decode(String.self, forKey: .text)
            let startsTurn = try container.decodeIfPresent(Bool.self, forKey: .startsTurn) ?? false
            self = .textDelta(text, startsTurn: startsTurn)
        case "tool_call":
            let id = try container.decode(String.self, forKey: .id)
            let name = try container.decode(String.self, forKey: .name)
            let argumentsJSON = try container.decodeIfPresent(String.self, forKey: .argumentsJSON)
            self = .toolCall(id: id, name: name, argumentsJSON: argumentsJSON)
        case "recovery_step":
            self = .recoveryStep(
                id: try container.decode(String.self, forKey: .id),
                channel: try container.decode(String.self, forKey: .channel),
                failed: try container.decode(Bool.self, forKey: .failed)
            )
        case "usage":
            let input = try container.decodeIfPresent(Int.self, forKey: .inputTokens)
            let output = try container.decodeIfPresent(Int.self, forKey: .outputTokens)
            self = .usage(inputTokens: input, outputTokens: output)
        case "done":
            self = .done
        case "error":
            let code = try container.decode(RunErrorCode.self, forKey: .code)
            let message = try container.decode(String.self, forKey: .message)
            var detail = try container.decodeIfPresent(RunErrorDetail.self, forKey: .errorDetail)
            // The reset time rides both the event and its detail; the event's
            // own field fills a detail that has none, so the quota copy never
            // depends on which of the two the engine sent.
            if let resetsAt = try container.decodeIfPresent(Int.self, forKey: .resetsAt),
                detail?.resetsAt == nil
            {
                detail = RunErrorDetail(
                    kind: detail?.kind ?? code.rawValue,
                    requiredProvider: detail?.requiredProvider,
                    configuredProvider: detail?.configuredProvider,
                    resetsAt: resetsAt
                )
            }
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
                    ) ?? [],
                    fullText: try container.decodeIfPresent(
                        [ApprovalFullTextRow].self, forKey: .fullText
                    ) ?? [],
                    scopeOffered: try container.decodeIfPresent(
                        Bool.self, forKey: .scopeOffered
                    ) ?? false,
                    askReason: try container.decodeIfPresent(String.self, forKey: .askReason),
                    alwaysAllowSite: try container.decodeIfPresent(
                        String.self, forKey: .alwaysAllowSite
                    )
                )
            )
        case "approval_resolved":
            let id = try container.decode(String.self, forKey: .approvalID)
            let raw = try container.decode(String.self, forKey: .status)
            self = .approvalResolved(id: id, status: ApprovalResolution(rawValue: raw))
        case "tool_step":
            self = .toolStep(try ToolStep(from: decoder))
        case "step_refused":
            self = .stepRefused(
                StepRefusedEvent(
                    tool: try container.decode(String.self, forKey: .tool),
                    refusal: try StepRefusal(from: decoder)
                )
            )
        case "secret_requested":
            self = .secretRequested(
                SecretRequestedEvent(
                    id: try container.decode(String.self, forKey: .requestID),
                    label: try container.decode(String.self, forKey: .label),
                    reason: try container.decode(String.self, forKey: .reason),
                    site: try container.decode(String.self, forKey: .site),
                    kind: try container.decode(SecretKind.self, forKey: .kind)
                )
            )
        case "secret_resolved":
            self = .secretResolved(
                id: try container.decode(String.self, forKey: .requestID),
                status: try container.decode(SecretRequestStatus.self, forKey: .status),
                entryRef: try container.decodeIfPresent(String.self, forKey: .entryRef)
            )
        case "help_requested":
            self = .helpRequested(
                HelpRequestedEvent(
                    id: try container.decode(String.self, forKey: .requestID),
                    kind: try container.decode(HelpKind.self, forKey: .kind)
                )
            )
        case "help_resolved":
            self = .helpResolved(
                id: try container.decode(String.self, forKey: .requestID),
                status: try container.decode(HelpStatus.self, forKey: .status)
            )
        default:
            throw RunEventDecodingError.unknownType(type)
        }
    }
}
