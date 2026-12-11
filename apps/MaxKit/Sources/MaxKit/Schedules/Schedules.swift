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
        try container.encodeIfPresent(cron, forKey: .cron)
        try container.encodeIfPresent(runAt, forKey: .runAt)
        try container.encodeIfPresent(timezone, forKey: .timezone)
        try container.encodeIfPresent(needsDesktop, forKey: .needsDesktop)
        try container.encodeIfPresent(approvalMode, forKey: .approvalMode)
        try container.encodeIfPresent(provider, forKey: .provider)
        try container.encodeIfPresent(enabled, forKey: .enabled)
    }
}

/// The glyph for a schedule's kind, per `docs/design.md`: recurring is the
/// clock, one-off is the calendar (the row adds its yellow clock badge).
public func scheduleGlyph(_ schedule: Schedule) -> MaxIcon {
    switch schedule.kind {
    case .cron: return .clockThree
    case .once: return .calendar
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
            "Made for \(made), but Max now uses \(current). It runs again when you switch back.",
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
    case nil: return id
    }
}

/// A short line for a schedule row in the given locale: when it runs, plus the linked
/// goal's title when there is one.
///
/// A cron reads as words ("Weekdays at 09:00", "Every 15 minutes"), and
/// one the recogniser does not know reads "Custom schedule", never the raw
/// cron. A one-off reads in the schedule's own timezone
/// ("Once · 31 Dec 2026 at 12:00").
public func scheduleSubtitle(
    _ schedule: Schedule, goals: [Goal], calendar: Calendar, locale: Locale
) -> String {
    let when: String
    switch schedule.kind {
    case .cron:
        when = cronSubtitle(schedule.cron, locale: locale)
    case .once:
        when = onceSubtitle(schedule, calendar: calendar, locale: locale)
    }
    guard let goalID = schedule.goalID,
        let goal = goals.first(where: { $0.id == goalID })
    else {
        return when
    }
    return "\(when) · \(goal.title)"
}

/// The create sheet's starting one-off time: one hour from `now`, rounded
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
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime]
    formatter.timeZone = timeZone
    return formatter.string(from: date)
}

/// The message a schedule screen shows when a schedule call fails.
///
/// maxd's 422 `detail` is English developer text ("Use a valid five-field
/// cron expression."), so a refused write reads as one plain sentence;
/// every other failure reads as `ownerFacingErrorText(for:)` says.
public func scheduleErrorMessage(for error: Error) -> String {
    if let clientError = error as? MaxClientError, case .http(422, _) = clientError {
        return String(
            localized: "Max couldn’t save this schedule. Check it and try again.", bundle: .module
        )
    }
    return ownerFacingErrorText(for: error)
}

/// "Once · 31 Dec 2026 at 12:00" in the schedule's timezone and locale.
private func onceSubtitle(_ schedule: Schedule, calendar: Calendar, locale: Locale) -> String {
    guard let runAt = schedule.runAt, let date = parseISO8601(runAt) else {
        return String(localized: LocalizedStringResource("Once", locale: locale, bundle: .module))
    }
    var calendar = calendar
    if let timeZone = TimeZone(identifier: schedule.timezone) {
        calendar.timeZone = timeZone
    }
    let formatter = DateFormatter()
    formatter.calendar = calendar
    formatter.timeZone = calendar.timeZone
    formatter.locale = locale
    formatter.dateFormat = "d MMM yyyy"
    let dateText = formatter.string(from: date)
    formatter.dateFormat = "HH:mm"
    let timeText = formatter.string(from: date)
    return String(
        localized: LocalizedStringResource(
            "Once · \(dateText) at \(timeText)", locale: locale, bundle: .module
        )
    )
}

/// Parses an ISO 8601 date-time, with or without fractional seconds.
private func parseISO8601(_ string: String) -> Date? {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let date = formatter.date(from: string) {
        return date
    }
    formatter.formatOptions = [.withInternetDateTime]
    return formatter.date(from: string)
}
