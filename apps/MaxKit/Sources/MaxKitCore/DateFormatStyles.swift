import Foundation

/// ISO 8601 date-times as maxd writes and reads them.
///
/// One shared format style each, instead of a new `ISO8601DateFormatter`
/// per call: building a formatter cost about a millisecond, on the main
/// actor for every message a chat loads or caches. A format style is an
/// immutable value, so sharing it across threads is safe.
enum ISO8601Dates {
    /// UTC with fractional seconds and a `Z`, as the engine writes its stamps.
    static let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
    /// UTC without fractional seconds.
    static let whole = Date.ISO8601FormatStyle()
}

/// The date of an ISO 8601 date-time, with or without fractional seconds
/// (Python's `isoformat` drops them when they are zero), at `Z` or any
/// UTC offset such as the engine's `+00:00`; nil when it is not one.
package func parseISO8601Date(_ text: String) -> Date? {
    if let date = try? ISO8601Dates.fractional.parse(text) { return date }
    return try? ISO8601Dates.whole.parse(text)
}

/// The date as ISO 8601 in UTC with fractional seconds and a `Z`.
package func iso8601UTCString(_ date: Date) -> String {
    ISO8601Dates.fractional.format(date)
}

/// "31 Dec 2026" in the calendar's timezone and the locale's month names.
///
/// A format style is a value Foundation keeps its compiled formatter for,
/// so a row that formats a date builds no `DateFormatter`.
package func dayMonthYearStyle(calendar: Calendar, locale: Locale) -> Date.VerbatimFormatStyle {
    Date.VerbatimFormatStyle(
        format: "\(day: .defaultDigits) \(month: .abbreviated) \(year: .padded(4))",
        locale: locale, timeZone: calendar.timeZone, calendar: calendar
    )
}

/// "09:05" on the 24-hour clock, in the calendar's timezone.
package func hourMinuteStyle(calendar: Calendar, locale: Locale) -> Date.VerbatimFormatStyle {
    Date.VerbatimFormatStyle(
        format: "\(hour: .twoDigits(clock: .twentyFourHour, hourCycle: .zeroBased)):\(minute: .twoDigits)",
        locale: locale, timeZone: calendar.timeZone, calendar: calendar
    )
}

/// "31 December" in the calendar's timezone and the locale's full month names.
package func dayFullMonthStyle(calendar: Calendar, locale: Locale) -> Date.VerbatimFormatStyle {
    Date.VerbatimFormatStyle(
        format: "\(day: .defaultDigits) \(month: .wide)",
        locale: locale, timeZone: calendar.timeZone, calendar: calendar
    )
}

/// "31 December 2026" in the calendar's timezone and the locale's full month names.
package func dayFullMonthYearStyle(calendar: Calendar, locale: Locale) -> Date.VerbatimFormatStyle {
    Date.VerbatimFormatStyle(
        format: "\(day: .defaultDigits) \(month: .wide) \(year: .padded(4))",
        locale: locale, timeZone: calendar.timeZone, calendar: calendar
    )
}

/// The time of day in the locale's own clock, as the system time picker
/// shows it: "9:00 AM" in US English, "09:00" in Turkish, in the
/// calendar's timezone. A `Locale.current` carries the owner's 12- or
/// 24-hour setting, so a row and the picker always agree. A 24-hour clock
/// always pads the hour ("09:00"): some systems' shortened Turkish style
/// prints "9:00", which the picker never shows.
package func localeTimeStyle(calendar: Calendar, locale: Locale) -> Date.FormatStyle {
    let base = Date.FormatStyle(locale: locale, calendar: calendar, timeZone: calendar.timeZone)
    switch locale.hourCycle {
    case .zeroToTwentyThree, .oneToTwentyFour:
        return base.hour(.twoDigits(amPM: .omitted)).minute(.twoDigits)
    default:
        return Date.FormatStyle(
            date: .omitted, time: .shortened, locale: locale, calendar: calendar, timeZone: calendar.timeZone
        )
    }
}

/// A wall-clock hour and minute (a cron slot) in the locale's own clock,
/// with no date or timezone to shift it.
package func localeClockText(hour: Int, minute: Int, locale: Locale) -> String {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? calendar.timeZone
    let parts = DateComponents(year: 2001, month: 1, day: 1, hour: hour, minute: minute)
    guard let date = calendar.date(from: parts) else {
        return String(format: "%02d:%02d", hour, minute)
    }
    return date.formatted(localeTimeStyle(calendar: calendar, locale: locale))
}
