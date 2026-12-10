import Foundation

/// The body for creating a schedule. Mirrors the engine's `ScheduleSpec`.
///
/// Every field is passed explicitly: the client invents no defaults for the
/// server, so the caller states the timezone, provider and approval mode.
public struct ScheduleSpec: Codable, Equatable, Sendable {
    public var goalID: String?
    public var prompt: String
    public var kind: ScheduleKind
    public var cron: String?
    public var runAt: String?
    public var timezone: String
    public var needsDesktop: Bool
    public var approvalMode: ApprovalMode
    public var provider: ProviderName
    public var enabled: Bool

    public init(
        goalID: String?, prompt: String, kind: ScheduleKind, cron: String?,
        runAt: String?, timezone: String, needsDesktop: Bool,
        approvalMode: ApprovalMode, provider: ProviderName, enabled: Bool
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

    /// Sends unset optionals as explicit nulls, so every field is on the wire.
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
        try container.encode(provider, forKey: .provider)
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

/// A short English line for a schedule row: when it runs, plus the linked
/// goal's title when there is one.
///
/// A simple cron pattern reads as words ("Weekdays at 09:00"); anything the
/// small recogniser does not know stays as the raw cron. A one-off reads in
/// the schedule's own timezone ("Once on 31 Dec 2026 at 12:00").
public func scheduleSubtitle(
    _ schedule: Schedule, goals: [Goal], calendar: Calendar
) -> String {
    let when: String
    switch schedule.kind {
    case .cron:
        when = cronSubtitle(schedule.cron)
    case .once:
        when = onceSubtitle(schedule, calendar: calendar)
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

/// The message a schedule screen shows when maxd refuses a write: its 422
/// `detail` entries joined, a plain string `detail`, or the error's own
/// words otherwise.
public func scheduleErrorMessage(for error: Error) -> String {
    guard let clientError = error as? MaxClientError,
        case .http(_, let body) = clientError
    else {
        return error.localizedDescription
    }
    if let fields = try? JSONDecoder().decode([String: String].self, from: Data(body.utf8)),
        let detail = fields["detail"]
    {
        return detail
    }
    struct Detail: Decodable {
        var detail: [Entry]
        struct Entry: Decodable {
            var msg: String
        }
    }
    if let parsed = try? JSONDecoder().decode(Detail.self, from: Data(body.utf8)),
        !parsed.detail.isEmpty
    {
        return parsed.detail.map(\.msg).joined(separator: " ")
    }
    return error.localizedDescription
}

/// Words for the cron patterns the recogniser knows, the raw cron otherwise.
private func cronSubtitle(_ cron: String?) -> String {
    guard let cron else { return "Repeats" }
    let fields = cron.split(separator: " ").map(String.init)
    guard fields.count == 5,
        let minute = clockField(fields[0], limit: 59),
        let hour = clockField(fields[1], limit: 23),
        fields[2] == "*", fields[3] == "*",
        let days = dayWords(fields[4])
    else {
        return cron
    }
    return "\(days) at \(padded(hour)):\(padded(minute))"
}

/// A plain number field inside its clock range, or nil for any pattern.
private func clockField(_ field: String, limit: Int) -> Int? {
    guard let value = Int(field), (0...limit).contains(value) else { return nil }
    return value
}

private func padded(_ value: Int) -> String {
    value < 10 ? "0\(value)" : "\(value)"
}

/// The weekday words for a day-of-week field, or nil when unrecognised.
private func dayWords(_ field: String) -> String? {
    switch field {
    case "*":
        return "Every day"
    case "1-5", "1,2,3,4,5":
        return "Weekdays"
    case "0,6", "6,0", "0,7", "7,0", "6,7", "7,6":
        return "Weekends"
    default:
        guard let day = Int(field), (0...7).contains(day) else { return nil }
        let names = [
            "Sundays", "Mondays", "Tuesdays", "Wednesdays",
            "Thursdays", "Fridays", "Saturdays", "Sundays",
        ]
        return names[day]
    }
}

/// "Once on 31 Dec 2026 at 12:00" in the schedule's timezone.
private func onceSubtitle(_ schedule: Schedule, calendar: Calendar) -> String {
    guard let runAt = schedule.runAt, let date = parseISO8601(runAt) else {
        return "Once"
    }
    var calendar = calendar
    if let timeZone = TimeZone(identifier: schedule.timezone) {
        calendar.timeZone = timeZone
    }
    let formatter = DateFormatter()
    formatter.calendar = calendar
    formatter.timeZone = calendar.timeZone
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.dateFormat = "d MMM yyyy 'at' HH:mm"
    return "Once on \(formatter.string(from: date))"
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
