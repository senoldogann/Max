import Foundation

/// One weekday chip in the schedule editor: the cron weekday it sends,
/// its short name, and its full name for the accessibility text sizes.
public struct ScheduleWeekday: Identifiable, Equatable, Sendable {
    /// The cron day-of-week, 0 (Sunday) to 6 (Saturday).
    public var cronValue: Int
    /// The short standalone name in the locale, such as "Mon" or "Pzt".
    public var shortName: String
    /// The full standalone name in the locale, such as "Monday" or
    /// "Pazartesi", for the chips that wrap at the accessibility sizes.
    public var fullName: String

    public var id: Int { cronValue }

    public init(cronValue: Int, shortName: String, fullName: String) {
        self.cronValue = cronValue
        self.shortName = shortName
        self.fullName = fullName
    }
}

/// The seven weekdays in the calendar's own week order (Monday first in
/// Turkey), each with its cron value and its short and full names in the
/// locale.
public func scheduleWeekdays(calendar: Calendar, locale: Locale) -> [ScheduleWeekday] {
    var localized = calendar
    localized.locale = locale
    let names = localized.shortStandaloneWeekdaySymbols
    let fullNames = localized.standaloneWeekdaySymbols
    let first = calendar.firstWeekday - 1
    return (0..<7).map { offset in
        let cronValue = (first + offset) % 7
        return ScheduleWeekday(
            cronValue: cronValue, shortName: names[cronValue], fullName: fullNames[cronValue]
        )
    }
}

/// The zone a schedule's own times are read and written in, or nil when
/// the engine sent one this build cannot read. The row and the editor both
/// use it, so a one-off reads the same hour in each (task 306).
public func scheduleTimeZone(_ schedule: Schedule) -> TimeZone? {
    TimeZone(identifier: schedule.timezone)
}

/// The cron weekday of a date in the calendar: 0 is Sunday.
public func scheduleCronWeekday(_ date: Date, calendar: Calendar) -> Int {
    calendar.component(.weekday, from: date) - 1
}

/// A schedule's next run after `now`, read in the schedule's own time
/// zone, or nil when it will not run: paused, a one-off already run or in
/// the past, or a custom cron this build cannot read.
public func scheduleNextRun(_ schedule: Schedule, now: Date, calendar: Calendar) -> Date? {
    guard schedule.enabled else { return nil }
    var calendar = calendar
    if let zone = TimeZone(identifier: schedule.timezone) {
        calendar.timeZone = zone
    }
    switch schedule.kind {
    case .once:
        guard schedule.lastSlot == nil, let runAt = schedule.runAt, let date = parseISO8601Date(runAt),
            date > now
        else {
            return nil
        }
        return date
    case .cron:
        guard let cron = schedule.cron, let recurrence = scheduleRecurrence(cron: cron) else { return nil }
        return nextRun(recurrence, after: now, calendar: calendar)
    case .unknown:
        return nil
    }
}

/// The first time after `now` a recurrence fires in `calendar`.
func nextRun(_ recurrence: ScheduleRecurrence, after now: Date, calendar: Calendar) -> Date? {
    var parts = DateComponents(hour: recurrence.hour, minute: recurrence.minute, second: 0)
    switch recurrence.repeats {
    case .daily:
        return calendar.nextDate(after: now, matching: parts, matchingPolicy: .nextTime)
    case .weekdays, .weekly:
        let days = recurrence.repeats == .weekdays ? Set(1...5) : recurrence.weekdays
        return days.compactMap { day -> Date? in
            var weekly = parts
            weekly.weekday = day + 1
            return calendar.nextDate(after: now, matching: weekly, matchingPolicy: .nextTime)
        }.min()
    case .monthly:
        parts.day = recurrence.dayOfMonth
        // `.strict` skips the months without that day, as cron does.
        return calendar.nextDate(after: now, matching: parts, matchingPolicy: .strict)
    case .once, .custom:
        return nil
    }
}

/// The row's line about when it runs next and how the last run went:
/// "Next: Fri 12 Dec, 9:00 AM", "Last run didn’t finish", both joined by a
/// dot, "Paused" for a paused schedule, or nil when there is nothing to say.
/// The engine reports only failures in a row, so a success adds nothing.
public func scheduleStatusText(_ schedule: Schedule, now: Date, calendar: Calendar, locale: Locale) -> String? {
    guard schedule.enabled else { return scheduleWord("Paused", locale: locale) }
    var parts: [String] = []
    if let next = scheduleNextRun(schedule, now: now, calendar: calendar) {
        var zoned = calendar
        if let zone = TimeZone(identifier: schedule.timezone) {
            zoned.timeZone = zone
        }
        let day = next.formatted(weekdayDayStyle(calendar: zoned, locale: locale))
        let when = "\(day), \(next.formatted(localeTimeStyle(calendar: zoned, locale: locale)))"
        parts.append(String(localized: LocalizedStringResource("Next: \(when)", table: "Schedules", locale: locale, bundle: .module)))
    }
    if (schedule.consecutiveFailures ?? 0) > 0 {
        parts.append(scheduleWord("Last run didn’t finish", locale: locale))
    }
    return parts.isEmpty ? nil : parts.joined(separator: " · ")
}

/// "Fri 12 Dec" in the calendar's time zone; the time follows in the
/// locale's own clock.
private func weekdayDayStyle(calendar: Calendar, locale: Locale) -> Date.VerbatimFormatStyle {
    Date.VerbatimFormatStyle(
        format: "\(weekday: .abbreviated) \(day: .defaultDigits) \(month: .abbreviated)",
        locale: locale, timeZone: calendar.timeZone, calendar: calendar
    )
}
