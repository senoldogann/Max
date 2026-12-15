import Foundation

/// A run error's wire code. Keep future codes so a newer engine's error remains legible.
public struct RunErrorCode: RawRepresentable, Codable, Hashable, Sendable {
    public let rawValue: String

    public init(rawValue: String) {
        self.rawValue = rawValue
    }

    public static let auth = Self(rawValue: "auth")
    public static let entitlement = Self(rawValue: "entitlement")
    public static let quota = Self(rawValue: "quota")
    public static let reset = Self(rawValue: "reset")
    public static let transient = Self(rawValue: "transient")
    public static let malformed = Self(rawValue: "malformed")
    public static let unavailable = Self(rawValue: "unavailable")
    public static let interrupted = Self(rawValue: "interrupted")
    public static let timedOut = Self(rawValue: "timed_out")
    public static let tooLate = Self(rawValue: "too_late")
    public static let noProgress = Self(rawValue: "no_progress")
    public static let ownerHoldExpired = Self(rawValue: "owner_hold_expired")

    /// Whether the engine sent a code this build does not know yet.
    /// The raw value is kept either way, so the error stays legible.
    public var isUnknown: Bool {
        switch self {
        case .auth, .entitlement, .quota, .reset, .transient, .malformed,
            .unavailable, .interrupted, .timedOut, .tooLate, .noProgress,
            .ownerHoldExpired:
            return false
        default:
            return true
        }
    }

    // Reserved for a display-only caption in the local chat cache.
    package static let cachedCaption = Self(rawValue: "cached_caption")

    public init(from decoder: Decoder) throws {
        self.init(rawValue: try decoder.singleValueContainer().decode(String.self))
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

/// Optional structural hint for errors that need more specific copy than a broad code.
public struct RunErrorDetail: Codable, Hashable, Sendable {
    public let kind: String
    public let requiredProvider: String?
    public let configuredProvider: String?
    /// When the provider says the usage limit resets, as epoch seconds.
    /// Nil when the provider does not say, so older readers see the same
    /// shape as before.
    public let resetsAt: Int?

    public init(
        kind: String, requiredProvider: String? = nil,
        configuredProvider: String? = nil, resetsAt: Int? = nil
    ) {
        self.kind = kind
        self.requiredProvider = requiredProvider
        self.configuredProvider = configuredProvider
        self.resetsAt = resetsAt
    }

    enum CodingKeys: String, CodingKey {
        case kind
        case requiredProvider = "required_provider"
        case configuredProvider = "configured_provider"
        case resetsAt = "resets_at"
    }
}

/// The error that ended the run a user message started, when it left no reply.
///
/// `canResume` says the run was cut off and the owner may resume it
/// through `POST /v1/runs/{run_id}/resume` (task 333); an older engine
/// sends no such key, which reads as false, so no Resume button shows
/// against it.
public struct MessageFailureOut: Codable, Hashable, Sendable {
    public var code: RunErrorCode
    public var message: String
    public var errorDetail: RunErrorDetail?
    public var canResume: Bool

    public init(
        code: RunErrorCode, message: String, errorDetail: RunErrorDetail?,
        canResume: Bool = false
    ) {
        self.code = code
        self.message = message
        self.errorDetail = errorDetail
        self.canResume = canResume
    }

    enum CodingKeys: String, CodingKey {
        case code
        case message
        case errorDetail = "error_detail"
        case canResume = "can_resume"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        code = try container.decode(RunErrorCode.self, forKey: .code)
        message = try container.decode(String.self, forKey: .message)
        errorDetail = try container.decodeIfPresent(RunErrorDetail.self, forKey: .errorDetail)
        canResume = try container.decodeIfPresent(Bool.self, forKey: .canResume) ?? false
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(code, forKey: .code)
        try container.encode(message, forKey: .message)
        try container.encodeIfPresent(errorDetail, forKey: .errorDetail)
        try container.encode(canResume, forKey: .canResume)
    }
}
