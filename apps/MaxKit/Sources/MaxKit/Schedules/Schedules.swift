import Foundation

/// The body for creating a schedule. Mirrors the engine's `ScheduleSpec`.
///
/// The caller states the timezone and approval mode. The provider may be
/// left out: the engine then pins the schedule to the provider it runs,
/// and refuses a provider it does not run.
public struct ScheduleSpec: Codable, Equatable, Sendable {
    public var goalID: String?
    public var prompt: String
    public var kind: ScheduleKind
    public var cron: String?
    public var runAt: String?
    public var timezone: String
    public var needsDesktop: Bool
    public var approvalMode: ApprovalMode
    public var provider: ProviderName?
    public var enabled: Bool

    public init(
        goalID: String?, prompt: String, kind: ScheduleKind, cron: String?,
        runAt: String?, timezone: String, needsDesktop: Bool,
        approvalMode: ApprovalMode, provider: ProviderName?, enabled: Bool
    ) {
        self.goalID = goalID
        self.prompt = prompt
        self.kind = kind
        self.cron = cron
        self.runAt = runAt
        self.timezone = timezone
        self.needsDesktop = needsDesktop
        self.approvalMode = approvalMode
        self.provider = provider
        self.enabled = enabled
    }

    enum CodingKeys: String, CodingKey {
        case goalID = "goal_id"
        case prompt
        case kind
        case cron
        case runAt = "run_at"
        case timezone
        case needsDesktop = "needs_desktop"
        case approvalMode = "approval_mode"
        case provider
        case enabled
    }

    /// Sends unset optionals as explicit nulls, except the provider: an
    /// omitted provider is how the engine knows to use its configured one.
    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(goalID, forKey: .goalID)
        try container.encode(prompt, forKey: .prompt)
        try container.encode(kind, forKey: .kind)
        try container.encode(cron, forKey: .cron)
        try container.encode(runAt, forKey: .runAt)
        try container.encode(timezone, forKey: .timezone)
        try container.encode(needsDesktop, forKey: .needsDesktop)
        try container.encode(approvalMode, forKey: .approvalMode)
        try container.encodeIfPresent(provider, forKey: .provider)
        try container.encode(enabled, forKey: .enabled)
    }
}

/// The body for updating a schedule. Mirrors the engine's `SchedulePatch`.
///
/// Only the fields that are set are sent: the engine merges the patch over
/// the stored schedule, and an explicit null would fail its validation.
/// The one exception is a patch that sets the kind: it sends the other
/// kind's field as an explicit null (`cron` for a one-off, `run_at` for a
/// cron), so switching kinds clears what the new kind must not carry.
public struct SchedulePatch: Codable, Equatable, Sendable {
    public var goalID: String?
    public var prompt: String?
    public var kind: ScheduleKind?
    public var cron: String?
    public var runAt: String?
    public var timezone: String?
    public var needsDesktop: Bool?
    public var approvalMode: ApprovalMode?
    public var provider: ProviderName?
    public var enabled: Bool?

    public init(
        goalID: String?, prompt: String?, kind: ScheduleKind?, cron: String?,
        runAt: String?, timezone: String?, needsDesktop: Bool?,
        approvalMode: ApprovalMode?, provider: ProviderName?, enabled: Bool?
    ) {
        self.goalID = goalID
        self.prompt = prompt
        self.kind = kind
        self.cron = cron
        self.runAt = runAt
        self.timezone = timezone
        self.needsDesktop = needsDesktop
        self.approvalMode = approvalMode
        self.provider = provider
        self.enabled = enabled
    }

    enum CodingKeys: String, CodingKey {
        case goalID = "goal_id"
        case prompt
        case kind
        case cron
        case runAt = "run_at"
        case timezone
        case needsDesktop = "needs_desktop"
        case approvalMode = "approval_mode"
        case provider
        case enabled
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(goalID, forKey: .goalID)
        try container.encodeIfPresent(prompt, forKey: .prompt)
        try container.encodeIfPresent(kind, forKey: .kind)
        if kind == .once, cron == nil {
            try container.encodeNil(forKey: .cron)
        } else {
            try container.encodeIfPresent(cron, forKey: .cron)
        }
        if kind == .cron, runAt == nil {
            try container.encodeNil(forKey: .runAt)
        } else {
            try container.encodeIfPresent(runAt, forKey: .runAt)
        }
        try container.encodeIfPresent(timezone, forKey: .timezone)
        try container.encodeIfPresent(needsDesktop, forKey: .needsDesktop)
        try container.encodeIfPresent(approvalMode, forKey: .approvalMode)
        try container.encodeIfPresent(provider, forKey: .provider)
        try container.encodeIfPresent(enabled, forKey: .enabled)
    }
}

/// The scheduler-wide hold: whether every schedule is paused at once.
/// Mirrors the engine's `SchedulerHoldOut`; `updatedAt` is nil until the
/// hold is first set.
public struct SchedulerHold: Codable, Equatable, Sendable {
    public var paused: Bool
    public var updatedAt: String?

    public init(paused: Bool, updatedAt: String?) {
        self.paused = paused
        self.updatedAt = updatedAt
    }

    enum CodingKeys: String, CodingKey {
        case paused
        case updatedAt = "updated_at"
    }
}

/// The glyph for a schedule's kind, per `docs/design/profile.md`: recurring is the
/// clock, one-off is the calendar (the row adds its yellow clock badge), and
/// a kind this build does not know reads as the clock.
public func scheduleGlyph(_ schedule: Schedule) -> MaxIcon {
    switch schedule.kind {
    case .cron: return .clockThree
    case .once: return .calendar
    case .unknown: return .clockThree
    }
}

/// The line under a blocked schedule's row, in the given locale, or nil
/// when the schedule can run or the blocked kind is not known here. The
/// providers read by their product names, never their ids.
public func scheduleBlockedLine(_ blocked: ScheduleBlocked?, locale: Locale) -> String? {
    guard let blocked, blocked.kind == "provider_mismatch" else {
        return nil
    }
    let made = scheduleProviderName(blocked.provider)
    let current = scheduleProviderName(blocked.configuredProvider)
    return String(
        localized: LocalizedStringResource(
            "Made for \(made), but Max now uses \(current). It runs again when you switch back.", table: "Schedules",
            locale: locale, bundle: .module
        )
    )
}

/// A provider's product name for an engine provider id: "Claude",
/// "Claude API", "OpenCode Go". An id this build does not know stays as
/// sent, so a newer engine's provider still names something.
public func scheduleProviderName(_ id: String) -> String {
    switch ProviderName(rawValue: id) {
    case .claudeSubscription: return "Claude"
    case .claudeAPI: return "Claude API"
    case .opencodeGo: return "OpenCode Go"
    case .unknown: return id
    }
}

/// When a schedule runs, in plain words for its row and its editor:
/// "Weekdays at 09:00", "Mon, Wed and Fri at 07:30", "Monthly on day 1 at
/// 09:00", or a one-off in the schedule's own time zone ("Once · 31 Dec
/// 2026 at 12:00"). A cron the editor's choices do not cover still reads
/// as words where it can ("Every 2 hours") and as "Custom schedule"
/// otherwise, never as the raw cron.
public func scheduleWhenText(_ schedule: Schedule, calendar: Calendar, locale: Locale) -> String {
    switch schedule.kind {
    case .cron:
        if let cron = schedule.cron, let recurrence = scheduleRecurrence(cron: cron) {
            return scheduleRecurrenceText(recurrence, calendar: calendar, locale: locale)
        }
        return cronSubtitle(schedule.cron, locale: locale)
    case .once:
        return onceSubtitle(schedule, calendar: calendar, locale: locale)
    case .unknown:
        return cronSubtitle(schedule.cron, locale: locale)
    }
}

/// The editor's starting one-off time: one hour from `now`, rounded
/// up to the next five minutes in `calendar`.
public func defaultOnceRunAt(now: Date, calendar: Calendar) -> Date {
    let hourLater = calendar.date(byAdding: .hour, value: 1, to: now) ?? now
    let parts = calendar.dateComponents(
        [.year, .month, .day, .hour, .minute, .second, .nanosecond],
        from: hourLater
    )
    var truncated = parts
    truncated.second = 0
    truncated.nanosecond = 0
    let minuteStart = calendar.date(from: truncated) ?? hourLater
    let minute = parts.minute ?? 0
    var delta = (5 - minute % 5) % 5
    if delta == 0, (parts.second ?? 0) != 0 || (parts.nanosecond ?? 0) != 0 {
        delta = 5
    }
    return calendar.date(byAdding: .minute, value: delta, to: minuteStart)
        ?? minuteStart
}

/// One-off dates for the wire: ISO 8601 with the timezone's UTC offset.
public func scheduleRunAtString(_ date: Date, timeZone: TimeZone) -> String {
    date.formatted(
        Date.ISO8601FormatStyle(timeSeparator: .colon, timeZoneSeparator: .colon, timeZone: timeZone)
    )
}

/// The message a schedule screen shows when a schedule call fails.
///
/// maxd's 422 `detail` is English developer text ("Use a valid five-field
/// cron expression."), so a refused write reads as one plain sentence;
/// every other failure reads as `ownerFacingErrorText(for:)` says. Two
/// refusals carry a wire code in the detail's `type` instead, so the
/// owner reads the actual reason in their language: a cron closer
/// than 15 minutes (`cron_too_frequent`) and a 21st enabled schedule
/// (`too_many_enabled_schedules`).
public func scheduleErrorMessage(for error: Error, locale: Locale = .current) -> String {
    if let clientError = error as? MaxClientError,
        case .http(422, let body) = clientError
    {
        switch scheduleRefusalCode(in: body) {
        case "cron_too_frequent":
            return String(
                localized: LocalizedStringResource(
                    "Schedules need at least 15 minutes between runs.", table: "Schedules",
                    locale: locale, bundle: .module
                )
            )
        case "too_many_enabled_schedules":
            return String(
                localized: LocalizedStringResource(
                    "You can have at most 20 schedules on at once. Turn one off first.", table: "Schedules",
                    locale: locale, bundle: .module
                )
            )
        default:
            return String(
                localized: LocalizedStringResource(
                    "Max couldn’t save this schedule. Check it and try again.", table: "Schedules",
                    locale: locale, bundle: .module
                )
            )
        }
    }
    return ownerFacingErrorText(for: error)
}

/// The first `type` code in a 422 body's `detail` list, or nil when
/// the body does not carry one.
private func scheduleRefusalCode(in body: String) -> String? {
    struct Envelope: Decodable {
        struct Detail: Decodable {
            let type: String
        }
        let detail: [Detail]
    }
    guard let data = body.data(using: .utf8),
        let envelope = try? JSONDecoder().decode(Envelope.self, from: data)
    else {
        return nil
    }
    return envelope.detail.first?.type
}

/// "Once · 31 Dec 2026 at 12:00 PM" in the schedule's timezone and locale,
/// the time in the locale's own clock.
private func onceSubtitle(_ schedule: Schedule, calendar: Calendar, locale: Locale) -> String {
    guard let runAt = schedule.runAt, let date = parseISO8601(runAt) else {
        return String(localized: LocalizedStringResource("Once", table: "Schedules", locale: locale, bundle: .module))
    }
    var calendar = calendar
    if let timeZone = TimeZone(identifier: schedule.timezone) {
        calendar.timeZone = timeZone
    }
    let dateText = date.formatted(dayMonthYearStyle(calendar: calendar, locale: locale))
    let timeText = date.formatted(localeTimeStyle(calendar: calendar, locale: locale))
    return String(
        localized: LocalizedStringResource(
            "Once · \(dateText) at \(timeText)", table: "Schedules", locale: locale, bundle: .module
        )
    )
}

/// Parses an ISO 8601 date-time, with or without fractional seconds.
private func parseISO8601(_ string: String) -> Date? {
    parseISO8601Date(string)
}
