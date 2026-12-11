import SwiftUI

/// How one activity row draws its leading icon: which glyph, in which tint,
/// on which circle.
public struct ActivityRowStyle: Equatable, Sendable {
    public var icon: MaxIcon
    /// The glyph's color.
    public var tint: MaxTheme.ColorToken
    /// The circle behind the glyph, drawn at `fillOpacity`.
    public var fill: MaxTheme.ColorToken
    public var fillOpacity: Double

    public init(icon: MaxIcon, tint: MaxTheme.ColorToken, fill: MaxTheme.ColorToken, fillOpacity: Double) {
        self.icon = icon
        self.tint = tint
        self.fill = fill
        self.fillOpacity = fillOpacity
    }
}

/// The icon, tint and circle of one activity kind.
///
/// A chat is neutral ink on the muted circle, scheduled work is blue, and
/// anything that ended badly is destructive; the colored kinds sit on a
/// 15% circle of their own color.
public func activityRowStyle(for kind: ActivityKind) -> ActivityRowStyle {
    switch kind {
    case .chat:
        return ActivityRowStyle(icon: .chat, tint: .textPrimary, fill: .surfaceMuted, fillOpacity: 1)
    case .scheduled:
        return ActivityRowStyle(icon: .clockThree, tint: .statusBlue, fill: .statusBlue, fillOpacity: 0.15)
    case .interrupted, .failed:
        return ActivityRowStyle(icon: .alert, tint: .destructive, fill: .destructive, fillOpacity: 0.15)
    }
}

/// One calendar day of activity: its start and its rows, newest first.
public struct ActivityDay: Identifiable, Equatable, Sendable {
    public var id: Date { start }
    public var start: Date
    public var items: [ActivityItem]

    public init(start: Date, items: [ActivityItem]) {
        self.start = start
        self.items = items
    }
}

/// The rows grouped by the calendar day they happened on, in the order
/// they arrive (newest first), so the list reads under day headers.
public func activityDays(_ items: [ActivityItem], calendar: Calendar) -> [ActivityDay] {
    var days: [ActivityDay] = []
    for item in items {
        let start = calendar.startOfDay(for: item.time)
        if let last = days.last, last.start == start {
            days[days.count - 1].items.append(item)
        } else {
            days.append(ActivityDay(start: start, items: [item]))
        }
    }
    return days
}

/// The header over one day of activity: "Today", "Yesterday", then the
/// day and month, with the year only when it is not the current one.
public func activityDayTitle(_ day: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
    if calendar.isDate(day, inSameDayAs: now) {
        return String(localized: LocalizedStringResource("Today", locale: locale, bundle: .module))
    }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
        calendar.isDate(day, inSameDayAs: yesterday)
    {
        return String(localized: LocalizedStringResource("Yesterday", locale: locale, bundle: .module))
    }
    let sameYear = calendar.component(.year, from: day) == calendar.component(.year, from: now)
    return formatted(day, format: sameYear ? "d MMMM" : "d MMMM yyyy", calendar: calendar, locale: locale)
}

/// The time on one activity row: 24-hour `HH:mm`, under its day header.
public func activityRowTimeText(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    clockText(date, calendar: calendar, locale: locale)
}

/// A short time for one row in the current locale: "just now", "5 min ago",
/// "Yesterday 14:05", then a date for anything older.
///
/// A time in the near future reads "just now" too: the engine's clock and this
/// machine's clock can disagree by a few seconds. The clock stays 24-hour, the
/// form the design uses; only the words and the month name follow the locale.
public func relativeTimeText(_ date: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
    let seconds = now.timeIntervalSince(date)
    if seconds < 60 {
        return String(localized: LocalizedStringResource("just now", locale: locale, bundle: .module))
    }
    if seconds < 3600 {
        return String(
            localized: LocalizedStringResource(
                "\(Int(seconds / 60)) min ago", locale: locale, bundle: .module
            )
        )
    }
    if calendar.isDate(date, inSameDayAs: now) {
        return String(
            localized: LocalizedStringResource(
                "Today \(clockText(date, calendar: calendar, locale: locale))",
                locale: locale, bundle: .module
            )
        )
    }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
        calendar.isDate(date, inSameDayAs: yesterday)
    {
        return String(
            localized: LocalizedStringResource(
                "Yesterday \(clockText(date, calendar: calendar, locale: locale))",
                locale: locale, bundle: .module
            )
        )
    }
    return dayText(date, calendar: calendar, locale: locale)
}

/// The time of day as 24-hour `HH:mm`, the form the design uses.
private func clockText(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    formatted(date, format: "HH:mm", calendar: calendar, locale: locale)
}

/// The day as `d MMM yyyy`, in the locale's month name, for rows older than yesterday.
private func dayText(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    formatted(date, format: "d MMM yyyy", calendar: calendar, locale: locale)
}

/// A formatter in the caller's locale, so the words stay English only when the
/// locale is English and the tests do not depend on where this machine is.
private func formatted(_ date: Date, format: String, calendar: Calendar, locale: Locale) -> String {
    let formatter = DateFormatter()
    formatter.locale = locale
    formatter.calendar = calendar
    formatter.timeZone = calendar.timeZone
    formatter.dateFormat = format
    return formatter.string(from: date)
}
