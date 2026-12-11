import Foundation

/// How often a new schedule runs, as the create sheet offers it: the owner
/// picks words and a time, never a cron expression.
public enum ScheduleFrequency: String, CaseIterable, Identifiable, Sendable {
    case once
    case daily
    case weekdays
    case weekly
    case hourly

    public var id: String { rawValue }

    /// The schedule kind this frequency sends.
    public var kind: ScheduleKind {
        self == .once ? .once : .cron
    }
}

/// The frequency's name in the create sheet, in the given locale.
public func scheduleFrequencyLabel(_ frequency: ScheduleFrequency, locale: Locale) -> String {
    let key: String.LocalizationValue
    switch frequency {
    case .once: key = "Once"
    case .daily: key = "Every day"
    case .weekdays: key = "Weekdays"
    case .weekly: key = "Weekly"
    case .hourly: key = "Every hour"
    }
    return String(localized: LocalizedStringResource(key, locale: locale, bundle: .module))
}

/// The cron a repeating frequency sends for a time of day and a cron
/// weekday (0 is Sunday), or nil for a one-off. Hourly runs on the hour,
/// so it ignores the time; only weekly reads the weekday.
public func scheduleCron(frequency: ScheduleFrequency, hour: Int, minute: Int, weekday: Int) -> String? {
    switch frequency {
    case .once: return nil
    case .daily: return "\(minute) \(hour) * * *"
    case .weekdays: return "\(minute) \(hour) * * 1-5"
    case .weekly: return "\(minute) \(hour) * * \(weekday)"
    case .hourly: return "0 * * * *"
    }
}

/// One weekday chip in the create sheet: the cron weekday it sends and its
/// short name.
public struct ScheduleWeekday: Identifiable, Equatable, Sendable {
    /// The cron day-of-week, 0 (Sunday) to 6 (Saturday).
    public var cronValue: Int
    /// The short standalone name in the locale, such as "Mon" or "Pzt".
    public var shortName: String

    public var id: Int { cronValue }

    public init(cronValue: Int, shortName: String) {
        self.cronValue = cronValue
        self.shortName = shortName
    }
}

/// The seven weekdays in the calendar's own week order (Monday first in
/// Turkey), each with its cron value and its short name in the locale.
public func scheduleWeekdays(calendar: Calendar, locale: Locale) -> [ScheduleWeekday] {
    var localized = calendar
    localized.locale = locale
    let names = localized.shortStandaloneWeekdaySymbols
    let first = calendar.firstWeekday - 1
    return (0..<7).map { offset in
        let cronValue = (first + offset) % 7
        return ScheduleWeekday(cronValue: cronValue, shortName: names[cronValue])
    }
}

/// The cron weekday of a date in the calendar: 0 is Sunday.
public func scheduleCronWeekday(_ date: Date, calendar: Calendar) -> Int {
    calendar.component(.weekday, from: date) - 1
}

/// The line naming the time zone a new schedule runs in, such as
/// "Time zone: Turkey Time"; the generic name in the locale, or the zone's
/// identifier when the system has no name for it.
public func scheduleTimeZoneText(_ timeZone: TimeZone, locale: Locale) -> String {
    let name = timeZone.localizedName(for: .generic, locale: locale) ?? timeZone.identifier
    return String(localized: LocalizedStringResource("Time zone: \(name)", locale: locale, bundle: .module))
}
