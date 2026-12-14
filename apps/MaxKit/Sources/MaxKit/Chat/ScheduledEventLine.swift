import Foundation
import SwiftUI

/// The quiet line a scheduled run's user turn draws in its home chat
/// (task 567): the schedule's prompt first line and when the run fired,
/// centered in `caption` like a time separator, with the schedule glyph.
/// It is not the owner's bubble: the owner did not write this turn, and
/// the reply under it is the run's answer. See `docs/design.md`,
/// "Screens and components → Chat".
public struct ScheduledEventLine: View {
    private let title: String

    public init(_ title: String) {
        self.title = title
    }

    public var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            MaxIcon.clockThree.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 2 }
                .accessibilityHidden(true)
            MaxTheme.verbatim(title, style: .caption)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .center)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("chat-scheduled-event")
    }
}

/// The event line's words: the prompt's first line, then when the run
/// fired — the time alone today ("Morning summary · 08:30"), the day
/// with it before that ("Morning summary · Yesterday 08:30"), in the
/// locale's own clock. A prompt with no first line reads as scheduled
/// work, never as an empty line.
public func scheduledEventText(
    _ message: ChatMessage, calendar: Calendar, locale: Locale, now: Date
) -> String {
    let firstLine = message.text.split(separator: "\n", maxSplits: 1).first.map(String.init)
    let title = firstLine.flatMap(oneLineText)
        ?? String(
            localized: LocalizedStringResource(
                "Scheduled work", locale: locale, bundle: .module
            )
        )
    let when = ChatTimeSeparator(date: message.date, includesDay: true)
        .label(calendar: calendar, locale: locale, now: now)
    return "\(title) · \(when)"
}

/// The message a feed row or a finished run's push scrolls to: the
/// scheduled event turn that run appended, named by its run id. Nil
/// when the transcript holds no such turn (an older engine's run, or a
/// reply whose event turn was cut), and the chat lands at its end as
/// it does today.
public func scheduledRunMessageID(in messages: [ChatMessage], runID: String?) -> UUID? {
    guard let runID, !runID.isEmpty else { return nil }
    return messages.first { $0.runID == runID }?.id
}

/// The badge a schedule's home chat carries in the chat list (task
/// 567): the schedule glyph and its name in a quiet capsule, so the one
/// row a schedule keeps reads as scheduled work at a glance. Shared by
/// the iPhone drawer and the Mac sidebar, so both name it the same.
public struct ScheduleChatBadge: View {
    public init() {}

    public var body: some View {
        HStack(spacing: 4) {
            MaxIcon.clockThree.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 12, height: 12)
                .accessibilityHidden(true)
            MaxTheme.text(localized("Scheduled"), style: .caption, color: .textSecondary)
                .lineLimit(1)
        }
        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
        .padding(.horizontal, 8)
        .padding(.vertical, 2)
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text(localized("Scheduled work")))
    }
}

/// The schedule glyph a schedule's home chat carries in the chat list
/// (task 596): icon only, in a fixed trailing slot, so the chip's words no
/// longer push one row's title out of line with the next. VoiceOver reads
/// `Scheduled`; every other row keeps the same empty slot, so the titles
/// are cut at the same place.
public struct ScheduleChatIcon: View {
    /// The slot's width, the same for every row whether or not it is a
    /// schedule's home chat.
    public static let slotWidth: CGFloat = 16

    private let isScheduled: Bool

    /// `isScheduled` whether this row is a schedule's home chat; a false
    /// row draws the empty slot and nothing for VoiceOver.
    public init(isScheduled: Bool) {
        self.isScheduled = isScheduled
    }

    public var body: some View {
        MaxIcon.clockThree.view(size: 12)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .frame(width: Self.slotWidth, alignment: .trailing)
            .opacity(isScheduled ? 1 : 0)
            .accessibilityHidden(!isScheduled)
            .accessibilityLabel(Text(localized("Scheduled")))
    }
}
