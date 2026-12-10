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
        MaxTheme.text(title, style: .caption)
            .frame(maxWidth: .infinity)
            .accessibilityAddTraits(.isHeader)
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
            return "Today"
        }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now),
           calendar.isDate(date, inSameDayAs: yesterday) {
            return "Yesterday"
        }
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.locale = locale
        formatter.dateStyle = .medium
        formatter.timeStyle = .none
        return formatter.string(from: date)
    }
}
