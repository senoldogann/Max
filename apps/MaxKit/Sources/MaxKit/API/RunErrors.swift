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

    /// Whether the engine sent a code this build does not know yet.
    /// The raw value is kept either way, so the error stays legible.
    public var isUnknown: Bool {
        switch self {
        case .auth, .entitlement, .quota, .reset, .transient, .malformed,
            .unavailable, .interrupted, .timedOut, .tooLate, .noProgress:
            return false
        default:
            return true
        }
    }

    // Reserved for a display-only caption in the local chat cache.
    static let cachedCaption = Self(rawValue: "cached_caption")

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

/// Localizes every known error code. Showing the unmodified engine text is
/// the contract only for unknown codes, so a newer engine can explain them.
public func runErrorText(for failure: MessageFailureOut, locale: Locale) -> String {
    if let detail = failure.errorDetail,
        let text = specificRunError(code: failure.code, detail: detail, locale: locale)
    {
        return text
    }
    let copy: LocalizedStringResource
    switch failure.code {
    case .auth:
        copy = .init("Connect your model provider and try again.", table: "API", locale: locale, bundle: .module)
    case .entitlement:
        copy = .init("Your provider account cannot use this model.", table: "API", locale: locale, bundle: .module)
    case .quota:
        copy = .init("Your model provider’s usage limit was reached.", table: "API", locale: locale, bundle: .module)
    case .reset:
        copy = .init("Your model provider reset the run. Try again.", table: "API", locale: locale, bundle: .module)
    case .transient:
        copy = .init("The model provider could not finish. Try again.", table: "API", locale: locale, bundle: .module)
    case .malformed:
        copy = .init("The model provider returned a reply Max could not use.", table: "API", locale: locale, bundle: .module)
    case .unavailable:
        copy = .init("Max could not start this run.", table: "API", locale: locale, bundle: .module)
    case .interrupted:
        copy = .init("Max stopped before this reply finished.", table: "API", locale: locale, bundle: .module)
    case .timedOut:
        // No kind hint (an older engine, or a provider timeout): stay generic
        // rather than calling every run a scheduled one.
        copy = .init("Timed out: this took too long.", table: "API", locale: locale, bundle: .module)
    case .tooLate:
        copy = .init(
            "Skipped: this scheduled run was more than 7 days late.", table: "API",
            locale: locale, bundle: .module
        )
    case .noProgress:
        // The engine's reason names the tools it repeated; that stays in
        // the stored detail and the log, not in the owner's bubble.
        copy = .init(
            "Stopped: Max kept repeating the same step without getting further.", table: "API",
            locale: locale, bundle: .module
        )
    default:
        return failure.message
    }
    return String(localized: copy)
}

private func specificRunError(code: RunErrorCode, detail: RunErrorDetail, locale: Locale) -> String? {
    let copy: LocalizedStringResource
    switch (code, detail.kind) {
    case (.quota, "quota"):
        guard let resetsAt = detail.resetsAt else { return nil }
        return quotaResetText(resetsAt: resetsAt, now: .now, locale: locale)
    case (.interrupted, "owner_stopped"):
        copy = .init("Stopped by the owner.", table: "API", locale: locale, bundle: .module)
    case (.interrupted, "engine_restarted"):
        copy = .init("Max restarted before this finished.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_chat"):
        copy = .init("Timed out: the reply took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_scheduled"):
        copy = .init("Timed out: the scheduled run took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_tidy"):
        copy = .init("Timed out: the memory tidy run took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_text_job"):
        copy = .init("Timed out: the job took too long.", table: "API", locale: locale, bundle: .module)
    case (.timedOut, "timed_out_silent"):
        copy = .init(
            "Stopped: no output and no tool activity for 10 minutes.", table: "API",
            locale: locale, bundle: .module
        )
    case (.unavailable, "schedule_provider_mismatch"):
        guard let required = detail.requiredProvider, let configured = detail.configuredProvider else { return nil }
        copy = .init(
            "Schedule requires \(required); Max is configured for \(configured).", table: "API",
            locale: locale, bundle: .module
        )
    case (.unavailable, "desktop_locked"):
        copy = .init("Unlock the Mac before using desktop controls.", table: "API", locale: locale, bundle: .module)
    case (.unavailable, "display_asleep"):
        copy = .init("Wake the Mac display before using desktop controls.", table: "API", locale: locale, bundle: .module)
    case (.unavailable, "allow_accessibility"):
        copy = .init("Allow Accessibility for Max in System Settings.", table: "API", locale: locale, bundle: .module)
    case (.unavailable, "allow_screen_recording"):
        copy = .init("Allow Screen Recording for Max in System Settings.", table: "API", locale: locale, bundle: .module)
    default:
        return nil
    }
    return String(localized: copy)
}

/// The quota sentence with the reset time, in the owner's language: the
/// provider's reset moment as a relative time, never parsed out of its
/// English message. A reset that already passed reads as the plain quota
/// sentence, since no time is left to name.
public func quotaResetText(resetsAt: Int, now: Date, locale: Locale) -> String {
    let resetDate = Date(timeIntervalSince1970: TimeInterval(resetsAt))
    guard resetDate > now else {
        return String(
            localized: LocalizedStringResource(
                "Your model provider’s usage limit was reached.", table: "API",
                locale: locale, bundle: .module
            )
        )
    }
    let formatter = RelativeDateTimeFormatter()
    formatter.locale = locale
    formatter.unitsStyle = .full
    let relative = formatter.localizedString(for: resetDate, relativeTo: now)
    return String(
        localized: LocalizedStringResource(
            "Your model provider’s usage limit was reached. It resets \(relative).", table: "API",
            locale: locale, bundle: .module
        )
    )
}
