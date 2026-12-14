import Foundation

/// Why one step was refused before any approval card existed,
/// mirroring the engine's `RefusalReason` (task 387).
///
/// An unknown raw value decodes as `.unknown` instead of failing, so a
/// newer engine's reason still shows the generic refused line instead
/// of dropping the event or the activity row that carries it.
public enum StepRefusalReason: OpenEnum {
    /// The owner's policy blocks the step's category.
    case blockedByPolicy
    /// The policy could not be read, so the step stopped.
    case policyUnreadable
    /// The owner held control of the live view.
    case ownerControl
    /// A native hard deny: Max itself, or a protected app.
    case hardDenied
    /// The step could not be shown safely on a card.
    case unshowable
    case unknown(String)

    public init(rawValue: String) {
        switch rawValue {
        case "blocked_by_policy": self = .blockedByPolicy
        case "policy_unreadable": self = .policyUnreadable
        case "owner_control": self = .ownerControl
        case "hard_denied": self = .hardDenied
        case "unshowable": self = .unshowable
        default: self = .unknown(rawValue)
        }
    }

    /// The wire value, so an unknown reason round-trips unchanged.
    public var rawValue: String {
        switch self {
        case .blockedByPolicy: return "blocked_by_policy"
        case .policyUnreadable: return "policy_unreadable"
        case .ownerControl: return "owner_control"
        case .hardDenied: return "hard_denied"
        case .unshowable: return "unshowable"
        case .unknown(let raw): return raw
        }
    }

    /// Whether the engine sent a reason this build does not know yet.
    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// One refused step, as the chat row and the activity row word it:
/// closed codes and card keys only, never an engine-written sentence.
///
/// `categories` is every applicable permission category, in the
/// engine's catalog order; the activity feed's `refusal` field carries
/// none, so it reads empty there. `titleKey` and `titleArgs` name the
/// step the way its approval card would have; the control and goal
/// arguments always arrive empty, because they carry page and owner
/// text. An unknown reason, category or title kind decodes openly.
public struct StepRefusal: Equatable, Sendable {
    public var reason: StepRefusalReason
    public var categories: [ApprovalCategory]
    public var titleKey: ApprovalTitleKey
    public var titleArgs: ApprovalTitleArgs

    public init(
        reason: StepRefusalReason,
        categories: [ApprovalCategory] = [],
        titleKey: ApprovalTitleKey = .generic,
        titleArgs: ApprovalTitleArgs = ApprovalTitleArgs()
    ) {
        self.reason = reason
        self.categories = categories
        self.titleKey = titleKey
        self.titleArgs = titleArgs
    }
}

extension StepRefusal: Decodable {
    enum CodingKeys: String, CodingKey {
        case reason
        case categories
        case titleKey = "title_key"
        case titleArgs = "title_args"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        reason = try container.decode(StepRefusalReason.self, forKey: .reason)
        categories = try container.decodeIfPresent(
            [ApprovalCategory].self, forKey: .categories
        ) ?? []
        titleKey = try container.decodeIfPresent(
            ApprovalTitleKey.self, forKey: .titleKey
        ) ?? .generic
        titleArgs = try container.decodeIfPresent(
            ApprovalTitleArgs.self, forKey: .titleArgs
        ) ?? ApprovalTitleArgs()
    }
}

/// One `step_refused` run event: the tool whose step was refused, and
/// the refusal. The tool name is the engine's own; the row never shows
/// it, naming the step from the title key instead.
public struct StepRefusedEvent: Equatable, Sendable {
    public var tool: String
    public var refusal: StepRefusal

    public init(tool: String, refusal: StepRefusal) {
        self.tool = tool
        self.refusal = refusal
    }
}
