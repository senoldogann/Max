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

/// A short English time for one row: "just now", "5 min ago", "Yesterday 14:05",
/// then a date for anything older.
///
/// A time in the near future reads "just now" too: the engine's clock and this
/// machine's clock can disagree by a few seconds.
public func relativeTimeText(_ date: Date, now: Date, calendar: Calendar) -> String {
    let seconds = now.timeIntervalSince(date)
    if seconds < 60 {
        return "just now"
    }
    if seconds < 3600 {
        return "\(Int(seconds / 60)) min ago"
    }
    if calendar.isDate(date, inSameDayAs: now) {
        return "Today \(clockText(date, calendar: calendar))"
    }
    if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
        calendar.isDate(date, inSameDayAs: yesterday)
    {
        return "Yesterday \(clockText(date, calendar: calendar))"
    }
    return dayText(date, calendar: calendar)
}

/// The time of day as 24-hour `HH:mm`, the form the design uses.
private func clockText(_ date: Date, calendar: Calendar) -> String {
    formatted(date, format: "HH:mm", calendar: calendar)
}

/// The day as `d MMM yyyy`, in English, for rows older than yesterday.
private func dayText(_ date: Date, calendar: Calendar) -> String {
    formatted(date, format: "d MMM yyyy", calendar: calendar)
}

/// A formatter that does not read the user's locale, so the text stays English and
/// the tests do not depend on where this machine is.
private func formatted(_ date: Date, format: String, calendar: Calendar) -> String {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.timeZone = calendar.timeZone
    formatter.dateFormat = format
    return formatter.string(from: date)
}
