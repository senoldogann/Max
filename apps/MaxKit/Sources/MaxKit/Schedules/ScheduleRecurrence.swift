import Foundation

/// How often a schedule runs, as the editor offers it: plain words, never
/// a cron expression. `custom` stands for a cron made elsewhere that fits
/// none of the other choices; the editor shows it read-only and offers it
/// only for such a schedule.
public enum ScheduleRepeat: String, CaseIterable, Identifiable, Sendable {
    case daily
    case weekdays
    case weekly
    case monthly
    case once
    case custom

    public var id: String { rawValue }

    /// The choices the editor always offers, in menu order.
    public static let choices: [ScheduleRepeat] = [.daily, .weekdays, .weekly, .monthly, .once]

    /// The schedule kind this choice sends; nil for `custom`, which keeps
    /// the stored one.
    public var kind: ScheduleKind? {
        switch self {
        case .once: return .once
        case .custom: return nil
        case .daily, .weekdays, .weekly, .monthly: return .cron
        }
    }
}

/// The repeat choice's name in the editor, in the given locale.
public func scheduleRepeatLabel(_ choice: ScheduleRepeat, locale: Locale) -> String {
    let key: String.LocalizationValue
    switch choice {
    case .daily: key = "Every day"
    case .weekdays: key = "Weekdays"
    case .weekly: key = "Weekly"
    case .monthly: key = "Monthly"
    case .once: key = "Once"
    case .custom: key = "Custom"
    }
    return String(localized: LocalizedStringResource(key, table: "Schedules", locale: locale, bundle: .module))
}

/// A repeating schedule in the editor's words: a repeat choice, a time of
/// day, the weekdays of a weekly one (cron days, 0 is Sunday) and the day
/// of a monthly one.
public struct ScheduleRecurrence: Equatable, Sendable {
    public var repeats: ScheduleRepeat
    public var hour: Int
    public var minute: Int
    public var weekdays: Set<Int>
    public var dayOfMonth: Int

    public init(repeats: ScheduleRepeat, hour: Int, minute: Int, weekdays: Set<Int> = [], dayOfMonth: Int = 1) {
        self.repeats = repeats
        self.hour = hour
        self.minute = minute
        self.weekdays = weekdays
        self.dayOfMonth = dayOfMonth
    }
}

private let allWeekdays: Set<Int> = [0, 1, 2, 3, 4, 5, 6]
private let workWeek: Set<Int> = [1, 2, 3, 4, 5]
private let weekend: Set<Int> = [0, 6]

/// The cron a recurrence sends, or nil when it cannot be sent: a one-off,
/// a custom cron, a weekly one with no day, or a time or day out of range.
/// A weekly choice of all seven days sends the daily cron and one of
/// Monday to Friday the weekdays cron, so the cron reads back the same.
public func scheduleCron(_ recurrence: ScheduleRecurrence) -> String? {
    let minute = recurrence.minute
    let hour = recurrence.hour
    guard (0...59).contains(minute), (0...23).contains(hour) else { return nil }
    switch recurrence.repeats {
    case .daily:
        return "\(minute) \(hour) * * *"
    case .weekdays:
        return "\(minute) \(hour) * * 1-5"
    case .weekly:
        let days = recurrence.weekdays
        guard !days.isEmpty, days.isSubset(of: allWeekdays) else { return nil }
        if days == allWeekdays { return "\(minute) \(hour) * * *" }
        if days == workWeek { return "\(minute) \(hour) * * 1-5" }
        return "\(minute) \(hour) * * " + days.sorted().map(String.init).joined(separator: ",")
    case .monthly:
        guard (1...31).contains(recurrence.dayOfMonth) else { return nil }
        return "\(minute) \(hour) \(recurrence.dayOfMonth) * *"
    case .once, .custom:
        return nil
    }
}

/// The recurrence a cron reads as, or nil when it fits none of the
/// editor's choices (every 15 minutes, a range of months, and so on):
/// the editor then shows it as `custom`. Sunday may be 0 or 7.
public func scheduleRecurrence(cron: String) -> ScheduleRecurrence? {
    let fields = cron.split(whereSeparator: \.isWhitespace).map(String.init)
    guard fields.count == 5, fields[3] == "*",
        let minute = plainNumber(fields[0], in: 0...59),
        let hour = plainNumber(fields[1], in: 0...23)
    else {
        return nil
    }
    let dayOfMonth = fields[2]
    let dayOfWeek = fields[4]
    if dayOfMonth != "*" {
        guard dayOfWeek == "*", let day = plainNumber(dayOfMonth, in: 1...31) else { return nil }
        return ScheduleRecurrence(repeats: .monthly, hour: hour, minute: minute, dayOfMonth: day)
    }
    if dayOfWeek == "*" {
        return ScheduleRecurrence(repeats: .daily, hour: hour, minute: minute)
    }
    guard let days = weekdaySet(dayOfWeek) else { return nil }
    if days == allWeekdays {
        return ScheduleRecurrence(repeats: .daily, hour: hour, minute: minute)
    }
    if days == workWeek {
        return ScheduleRecurrence(repeats: .weekdays, hour: hour, minute: minute)
    }
    return ScheduleRecurrence(repeats: .weekly, hour: hour, minute: minute, weekdays: days)
}

/// A recurrence in plain words: "Every day at 8:15 AM", "Weekdays at
/// 9:00 AM", "Mondays at 10:00 AM", "Mon, Wed and Fri at 7:30 AM",
/// "Monthly on day 1 at 9:00 AM" ("Hafta içi saat 09:00" in Turkish). The
/// time is in the locale's own clock, as the time picker shows it; the
/// weekday names follow the calendar's week order.
public func scheduleRecurrenceText(_ recurrence: ScheduleRecurrence, calendar: Calendar, locale: Locale) -> String {
    let time = localeClockText(hour: recurrence.hour, minute: recurrence.minute, locale: locale)
    let days: String
    switch recurrence.repeats {
    case .daily:
        days = scheduleWord("Every day", locale: locale)
    case .weekdays:
        days = scheduleWord("Weekdays", locale: locale)
    case .weekly:
        days = weeklyDaysText(recurrence.weekdays, calendar: calendar, locale: locale)
    case .monthly:
        let day = recurrence.dayOfMonth
        return String(
            localized: LocalizedStringResource("Monthly on day \(day) at \(time)", table: "Schedules", locale: locale, bundle: .module)
        )
    case .once, .custom:
        return scheduleRepeatLabel(recurrence.repeats, locale: locale)
    }
    return String(localized: LocalizedStringResource("\(days) at \(time)", table: "Schedules", locale: locale, bundle: .module))
}

/// "Weekends", "Mondays", or the short names joined as a list.
private func weeklyDaysText(_ days: Set<Int>, calendar: Calendar, locale: Locale) -> String {
    if days == weekend { return scheduleWord("Weekends", locale: locale) }
    if days.count == 1, let day = days.first, let name = everyWeekdayName(day, locale: locale) {
        return name
    }
    let names = scheduleWeekdays(calendar: calendar, locale: locale)
        .filter { days.contains($0.cronValue) }
        .map(\.shortName)
    return names.formatted(.list(type: .and).locale(locale))
}

/// "Mondays" and so on for one cron weekday (0 is Sunday).
private func everyWeekdayName(_ day: Int, locale: Locale) -> String? {
    let keys: [String.LocalizationValue] = [
        "Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays",
    ]
    guard keys.indices.contains(day) else { return nil }
    return scheduleWord(keys[day], locale: locale)
}

/// A comma list of single cron weekdays, 7 read as Sunday, or `1-5`.
private func weekdaySet(_ field: String) -> Set<Int>? {
    if field == "1-5" { return workWeek }
    var days: Set<Int> = []
    for part in field.split(separator: ",", omittingEmptySubsequences: false) {
        guard let day = plainNumber(String(part), in: 0...7) else { return nil }
        days.insert(day == 7 ? 0 : day)
    }
    return days.isEmpty ? nil : days
}

/// A field of plain digits inside `range`, or nil for any cron pattern.
private func plainNumber(_ field: String, in range: ClosedRange<Int>) -> Int? {
    guard !field.isEmpty, field.allSatisfy(\.isASCIIDigit), let value = Int(field), range.contains(value) else {
        return nil
    }
    return value
}

func scheduleWord(_ key: String.LocalizationValue, locale: Locale) -> String {
    String(localized: LocalizedStringResource(key, table: "Schedules", locale: locale, bundle: .module))
}

extension Character {
    fileprivate var isASCIIDigit: Bool { ("0"..."9").contains(self) }
}
