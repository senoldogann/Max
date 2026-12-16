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
/// 15% circle of their own color. A kind this build does not know reads
/// as a chat: neutral, never alarming.
public func activityRowStyle(for kind: ActivityKind) -> ActivityRowStyle {
    switch kind {
    case .chat:
        return ActivityRowStyle(icon: .chat, tint: .textPrimary, fill: .surfaceMuted, fillOpacity: 1)
    case .scheduled:
        return ActivityRowStyle(icon: .clockThree, tint: .statusBlue, fill: .statusBlue, fillOpacity: 0.15)
    case .interrupted, .failed:
        return ActivityRowStyle(icon: .alert, tint: .destructive, fill: .destructive, fillOpacity: 0.15)
    case .unknown:
        return ActivityRowStyle(icon: .chat, tint: .textPrimary, fill: .surfaceMuted, fillOpacity: 1)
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

/// One calendar day of rows for a Mac content page, in the activity
/// timeline's grouping (`docs/mac-design.md` step 6): the day's start
/// and its rows in arrival order.
public struct MaxDayGroup<Item>: Identifiable {
    public var id: Date { start }
    public var start: Date
    public var items: [Item]

    public init(start: Date, items: [Item]) {
        self.start = start
        self.items = items
    }
}

/// Rows grouped by the calendar day of `date`, days in the order they
/// first arrive and rows in arrival order within a day. A day whose
/// rows arrive apart (the ideas list is in the engine's order, not
/// sorted by time) still forms one group, so no day header repeats.
/// Pure: the caller passes the calendar.
public func maxDayGroups<Item>(
    _ items: [Item], calendar: Calendar, date: (Item) -> Date
) -> [MaxDayGroup<Item>] {
    var groups: [MaxDayGroup<Item>] = []
    for item in items {
        let start = calendar.startOfDay(for: date(item))
        if let index = groups.firstIndex(where: { $0.start == start }) {
            groups[index].items.append(item)
        } else {
            groups.append(MaxDayGroup(start: start, items: [item]))
        }
    }
    return groups
}

/// The header over one day of activity: "Today", "Yesterday", then the
/// day and month, with the year only when it is not the current one.
public func activityDayTitle(_ day: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
    if calendar.isDate(day, inSameDayAs: now) {
        return String(localized: LocalizedStringResource("Today", table: "Shared", locale: locale, bundle: .module))
    }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
        calendar.isDate(day, inSameDayAs: yesterday)
    {
        return String(localized: LocalizedStringResource("Yesterday", table: "Shared", locale: locale, bundle: .module))
    }
    let sameYear = calendar.component(.year, from: day) == calendar.component(.year, from: now)
    let style = sameYear
        ? dayFullMonthStyle(calendar: calendar, locale: locale)
        : dayFullMonthYearStyle(calendar: calendar, locale: locale)
    return day.formatted(style)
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
        return String(localized: LocalizedStringResource("just now", table: "Shared", locale: locale, bundle: .module))
    }
    if seconds < 3600 {
        return String(
            localized: LocalizedStringResource(
                "\(Int(seconds / 60)) min ago", table: "Shared", locale: locale, bundle: .module
            )
        )
    }
    if calendar.isDate(date, inSameDayAs: now) {
        return String(
            localized: LocalizedStringResource(
                "Today \(clockText(date, calendar: calendar, locale: locale))", table: "ActivityActions",
                locale: locale, bundle: .module
            )
        )
    }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
        calendar.isDate(date, inSameDayAs: yesterday)
    {
        return String(
            localized: LocalizedStringResource(
                "Yesterday \(clockText(date, calendar: calendar, locale: locale))", table: "Shared",
                locale: locale, bundle: .module
            )
        )
    }
    return dayText(date, calendar: calendar, locale: locale)
}

/// The time of day as 24-hour `HH:mm`, the form the design uses.
private func clockText(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    date.formatted(hourMinuteStyle(calendar: calendar, locale: locale))
}

/// The day as `d MMM yyyy`, in the locale's month name, for rows older than yesterday.
private func dayText(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    date.formatted(dayMonthYearStyle(calendar: calendar, locale: locale))
}
