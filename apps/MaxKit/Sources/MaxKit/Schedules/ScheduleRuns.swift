import Foundation

/// The engine's answer to Run now (task 541): the started run, or one
/// waiting its turn in the scheduled queue (`state == "queued"`, run id
/// nil). `state` stays a plain string so a newer engine's value decodes.
public struct ScheduleRunStart: Codable, Equatable, Sendable {
    public var runID: String?
    public var conversationID: String?
    public var scheduleID: String
    public var state: String

    public init(runID: String?, conversationID: String?, scheduleID: String, state: String) {
        self.runID = runID
        self.conversationID = conversationID
        self.scheduleID = scheduleID
        self.state = state
    }

    enum CodingKeys: String, CodingKey {
        case runID = "run_id"
        case conversationID = "conversation_id"
        case scheduleID = "schedule_id"
        case state
    }
}

/// One run of a schedule, as `GET /v1/schedules/{id}/runs` lists it,
/// newest first (task 541). `status` stays a plain string so an unknown
/// status from a newer engine still decodes and shows as sent.
public struct ScheduleRun: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var status: String
    public var createdAt: String
    public var finishedAt: String?

    public init(id: String, status: String, createdAt: String, finishedAt: String?) {
        self.id = id
        self.status = status
        self.createdAt = createdAt
        self.finishedAt = finishedAt
    }

    enum CodingKeys: String, CodingKey {
        case id
        case status
        case createdAt = "created_at"
        case finishedAt = "finished_at"
    }
}

/// The word for a run's status in the history list, in the owner's
/// language; an unknown status stays as the engine sent it.
public func scheduleRunStatusText(_ run: ScheduleRun, locale: Locale = .current) -> String {
    let key: String.LocalizationValue
    switch run.status {
    case "queued": key = "Waiting its turn"
    case "running": key = "In progress"
    case "done": key = "Finished"
    case "error": key = "Didn’t finish"
    default: return run.status
    }
    return String(
        localized: LocalizedStringResource(key, table: "Schedules", locale: locale, bundle: .module)
    )
}

/// When a run happened: its finish when it has one, else its start, in
/// the device's clock and locale; the raw stamp stays if it cannot parse.
public func scheduleRunTimeText(_ run: ScheduleRun, calendar: Calendar, locale: Locale) -> String {
    let stamp = run.finishedAt ?? run.createdAt
    guard let date = parseISO8601Date(stamp) else { return stamp }
    let day = date.formatted(dayMonthYearStyle(calendar: calendar, locale: locale))
    let time = date.formatted(localeTimeStyle(calendar: calendar, locale: locale))
    return "\(day) \(time)"
}
