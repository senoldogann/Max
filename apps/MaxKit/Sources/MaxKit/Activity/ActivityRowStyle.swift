import SwiftUI

/// How one activity row draws its leading icon: which glyph, in which tint.
public struct ActivityRowStyle: Equatable, Sendable {
    public var icon: MaxIcon
    public var tint: MaxTheme.ColorToken

    public init(icon: MaxIcon, tint: MaxTheme.ColorToken) {
        self.icon = icon
        self.tint = tint
    }
}

/// The icon and tint of one activity kind.
///
/// A chat is neutral, scheduled work is blue, and anything that ended badly is destructive.
public func activityRowStyle(for kind: ActivityKind) -> ActivityRowStyle {
    switch kind {
    case .chat: return ActivityRowStyle(icon: .chat, tint: .textSecondary)
    case .scheduled: return ActivityRowStyle(icon: .clockThree, tint: .statusBlue)
    case .interrupted, .failed: return ActivityRowStyle(icon: .alert, tint: .destructive)
    }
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
