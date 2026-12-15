import Foundation

/// The step only the owner may pass (task 249); an unknown kind from
/// a newer engine decodes as `.unknown`, never a failure.
public enum HelpKind: OpenEnum {
    case login, captcha, payment
    case unknown(raw: String)

    public init(rawValue: String) {
        self = (["login": .login, "captcha": .captcha, "payment": .payment] as [String: HelpKind])[rawValue]
            ?? .unknown(raw: rawValue)
    }

    public var rawValue: String {
        switch self {
        case .login: return "login"
        case .captcha: return "captcha"
        case .payment: return "payment"
        case .unknown(let raw): return raw
        }
    }

    public var isUnknown: Bool { if case .unknown = self { true } else { false } }
}

/// Where one help request stands; `pending` is this build's word
/// before the engine's `continued` or `stopped` settles it.
public enum HelpStatus: OpenEnum {
    case pending, continued, stopped
    case unknown(raw: String)

    public init(rawValue: String) {
        self = (["pending": .pending, "continued": .continued, "stopped": .stopped] as [String: HelpStatus])[rawValue]
            ?? .unknown(raw: rawValue)
    }

    public var rawValue: String {
        switch self {
        case .pending: return "pending"
        case .continued: return "continued"
        case .stopped: return "stopped"
        case .unknown(let raw): return raw
        }
    }

    public var isUnknown: Bool { if case .unknown = self { true } else { false } }
}

/// The `help_requested` event: kind only, never page text or typing.
public struct HelpRequestedEvent: Equatable, Sendable {
    public var id: String
    public var kind: HelpKind

    public init(id: String, kind: HelpKind) {
        self.id = id
        self.kind = kind
    }
}
