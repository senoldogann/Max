import Foundation
import SwiftUI

/// The centered `caption` line between days of a conversation.
public struct ChatDateSeparator: View {

    private let title: String

    public init(_ title: String) {
        self.title = title
    }

    public init(date: Date, calendar: Calendar = .current, locale: Locale = .current) {
        self.init(Self.title(for: date, calendar: calendar, locale: locale))
    }

    public var body: some View {
        MaxTheme.verbatim(title, style: .caption)
            .frame(maxWidth: .infinity)
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("chat-date-separator")
    }

    /// "Today", "Yesterday", or the date; the formatter stays out of the view body.
    ///
    /// Pure and `nonisolated`, so the tests can call it without hopping to the main actor.
    public nonisolated static func title(
        for date: Date,
        calendar: Calendar = .current,
        locale: Locale = .current,
        now: Date = .now
    ) -> String {
        if calendar.isDate(date, inSameDayAs: now) {
            return String(localized: LocalizedStringResource("Today", table: "Shared", locale: locale, bundle: .module))
        }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
           calendar.isDate(date, inSameDayAs: yesterday) {
            return String(localized: LocalizedStringResource("Yesterday", table: "Shared", locale: locale, bundle: .module))
        }
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.locale = locale
        formatter.dateStyle = .medium
        formatter.timeStyle = .none
        return formatter.string(from: date)
    }
}

struct ChatTimeSeparator {
    let date: Date
    let includesDay: Bool

    /// The time alone for today and for a gap within a day, "Yesterday 11:50"
    /// for yesterday, and the short date with the time before that ("9 Dec
    /// 13:26"), with the year only when it is not this year's.
    func label(calendar: Calendar, locale: Locale, now: Date) -> String {
        let time = date.formatted(Date.FormatStyle(
            date: .omitted, time: .shortened, locale: locale, calendar: calendar, timeZone: calendar.timeZone
        ))
        guard includesDay, !calendar.isDate(date, inSameDayAs: now) else { return time }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
            calendar.isDate(date, inSameDayAs: yesterday)
        {
            return String(localized: LocalizedStringResource("Yesterday \(time)", table: "Shared", locale: locale, bundle: .module))
        }
        var day = Date.FormatStyle(locale: locale, calendar: calendar, timeZone: calendar.timeZone)
            .day().month(.abbreviated)
        if !calendar.isDate(date, equalTo: now, toGranularity: .year) {
            day = day.year()
        }
        return "\(date.formatted(day)) \(time)"
    }
}

func chatTimeSeparators(_ messages: [ChatMessage], calendar: Calendar) -> [UUID: ChatTimeSeparator] {
    var separators: [UUID: ChatTimeSeparator] = [:]
    var previous: Date?
    for message in messages {
        let newDay = previous.map { !calendar.isDate($0, inSameDayAs: message.date) } ?? true
        let afterGap = previous.map { message.date.timeIntervalSince($0) >= 30 * 60 } ?? false
        if newDay || afterGap {
            separators[message.id] = ChatTimeSeparator(date: message.date, includesDay: newDay)
        }
        previous = message.date
    }
    return separators
}
