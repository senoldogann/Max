import Foundation

/// What Max is asking the owner for on a secret card (task 576). An
/// unknown kind from a newer engine decodes as `.unknown` and the card
/// words itself as a password, so adding a kind never breaks this build.
public enum SecretKind: OpenEnum {
    case password
    case apiKey
    case code
    case unknown(raw: String)

    public init(rawValue: String) {
        switch rawValue {
        case "password": self = .password
        case "api_key": self = .apiKey
        case "code": self = .code
        default: self = .unknown(raw: rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .password: return "password"
        case .apiKey: return "api_key"
        case .code: return "code"
        case .unknown(let raw): return raw
        }
    }

    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// Where one secret card stands. An unknown status decodes as
/// `.unknown` and the card shows no field: this build cannot say what
/// the engine did with it.
public enum SecretRequestStatus: OpenEnum {
    case pending
    case saved
    case cancelled
    case expired
    case unknown(raw: String)

    public init(rawValue: String) {
        switch rawValue {
        case "pending": self = .pending
        case "saved": self = .saved
        case "cancelled": self = .cancelled
        case "expired": self = .expired
        default: self = .unknown(raw: rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .pending: return "pending"
        case .saved: return "saved"
        case .cancelled: return "cancelled"
        case .expired: return "expired"
        case .unknown(let raw): return raw
        }
    }

    public var isUnknown: Bool {
        if case .unknown = self { return true }
        return false
    }
}

/// The `secret_requested` run event: the card's copy only. The value
/// the owner types is never in an event, on either side of the wire.
public struct SecretRequestedEvent: Equatable, Sendable {
    public var id: String
    public var label: String
    public var reason: String
    /// The site or service that asked, as Max named it. Untrusted text:
    /// it renders verbatim, so the owner can tell who is asking even
    /// when the request came from page content.
    public var site: String
    public var kind: SecretKind

    public init(id: String, label: String, reason: String, site: String, kind: SecretKind) {
        self.id = id
        self.label = label
        self.reason = reason
        self.site = site
        self.kind = kind
    }
}

/// One secret card as the list and save routes answer it. Never carries
/// the value; `entryRef` is the opaque vault ref once saved.
public struct SecretRequest: Decodable, Equatable, Sendable, Identifiable {
    public var id: String
    public var runID: String
    public var label: String
    public var reason: String
    public var site: String
    public var kind: SecretKind
    public var status: SecretRequestStatus
    public var entryRef: String?
    public var createdAt: String
    public var decidedAt: String?
    public var decidedByDevice: Int?
    public var decidedCredentialKind: String?
    public var conversationID: String?

    enum CodingKeys: String, CodingKey {
        case id
        case runID = "run_id"
        case label
        case reason
        case site
        case kind
        case status
        case entryRef = "entry_ref"
        case createdAt = "created_at"
        case decidedAt = "decided_at"
        case decidedByDevice = "decided_by_device"
        case decidedCredentialKind = "decided_credential_kind"
        case conversationID = "conversation_id"
    }
}
