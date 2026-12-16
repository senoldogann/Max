import Foundation
import SwiftUI

/// A scheduled run's quiet chip in chat (task 860), shared by iPhone and Mac.
public struct ScheduledEventLine: View {
    private let prompt: String
    private let title: String
    private let time: String
    private let locale: Locale
    private let onOpenSchedule: (() -> Void)?
    @State private var isExpanded = false
    @State private var isHovered = false
    @FocusState private var isFocused: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    public init(
        prompt: String, title: String? = nil, date: Date,
        calendar: Calendar = .current, locale: Locale = .current, now: Date = .now,
        onOpenSchedule: (() -> Void)? = nil
    ) {
        self.prompt = prompt
        self.title = scheduledEventTitle(prompt: prompt, scheduleTitle: title, locale: locale)
        self.time = scheduledEventTime(date, calendar: calendar, locale: locale, now: now)
        self.locale = locale
        self.onOpenSchedule = onOpenSchedule
    }

    /// The pre-860 preview call; the screen uses the full initializer.
    public init(_ title: String) {
        self.init(prompt: title, title: title, date: .now)
    }

    private var isAX: Bool { dynamicTypeSize.isAccessibilitySize }

    public var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                chip
                if isExpanded { expanded }
            }
            .frame(maxWidth: isExpanded ? 540 : (isAX ? .infinity : nil), alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(isExpanded ? MaxTheme.ColorToken.background.color : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(
                    isHovered ? MaxTheme.ColorToken.controlStroke.color
                        : MaxTheme.ColorToken.separator.color,
                    lineWidth: 1
                ))
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-scheduled-event")
    }

    private var chip: some View {
        Button(action: toggle) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 5) {
                    MaxIcon.calendarClock.view(size: isAX ? 21 : 15)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .accessibilityHidden(true)
                    MaxTheme.text(localized("Scheduled task", table: "Chat"), style: .caption)
                        .fontWeight(.medium)
                        .lineLimit(1)
                        .fixedSize()
                    if !isAX {
                        titleText.lineLimit(1)
                        timeText.padding(.leading, 1)
                    } else {
                        Spacer(minLength: 4)
                        timeText
                    }
                    MaxIcon.collapse.view(size: isAX ? 19 : 14)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .rotationEffect(.degrees(isExpanded ? 180 : 0))
                        .accessibilityHidden(true)
                }
                if isAX {
                    titleText.lineLimit(2).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, isAX ? 12 : 9)
            .padding(.vertical, isAX ? 10 : 8)
            .frame(maxWidth: isAX ? .infinity : nil, minHeight: isAX ? nil : 36, alignment: .leading)
            .background(isHovered ? MaxTheme.ColorToken.surfaceMuted.color : Color.clear)
        }
        .buttonStyle(.plain)
        .contentShape(Rectangle())
        .onHover { isHovered = $0 }
        .maxPointerCursor()
        .focusEffectDisabled()
        .focused($isFocused)
        .overlay {
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.link.color, lineWidth: 2)
                .opacity(isFocused ? 1 : 0)
                .allowsHitTesting(false)
        }
        .onKeyPress(.return) {
            toggle()
            return .handled
        }
        .accessibilityLabel(
            Text(verbatim: scheduledEventAccessibilityLabel(
                title: title, isExpanded: isExpanded, locale: locale
            ))
        )
        .accessibilityIdentifier("chat-scheduled-event-toggle")
    }

    private var titleText: some View {
        MaxTheme.verbatim(title, style: .rowSubtitle).fontWeight(.medium).truncationMode(.tail)
    }

    private var timeText: some View {
        MaxTheme.verbatim(time, style: .caption).lineLimit(1).fixedSize()
    }

    private var expanded: some View {
        VStack(alignment: .leading, spacing: 9) {
            Rectangle()
                .fill(MaxTheme.ColorToken.separator.color)
                .frame(height: 1)
                .accessibilityHidden(true)
            MaxTheme.verbatim(prompt, style: .rowSubtitle, color: .textSecondary)
                .lineSpacing(3)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("chat-scheduled-event-prompt")
            if let onOpenSchedule {
                Button(action: onOpenSchedule) {
                    HStack(spacing: 3) {
                        MaxTheme.text(localized("Open schedule", table: "Chat"), style: .caption, color: .link)
                            .fontWeight(.semibold)
                        MaxIcon.disclosure.view(size: 13)
                            .foregroundStyle(MaxTheme.ColorToken.link.color)
                    }
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .accessibilityIdentifier("chat-scheduled-event-open")
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 10)
        .padding(.bottom, 11)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func toggle() {
        if reduceMotion {
            isExpanded.toggle()
        } else {
            withAnimation(.easeOut(duration: 0.16)) { isExpanded.toggle() }
        }
    }
}

/// The schedule's title, else the prompt's first line, else "Scheduled work".
public func scheduledEventTitle(prompt: String, scheduleTitle: String?, locale: Locale) -> String {
    if let title = scheduleTitle.flatMap(oneLineText) { return title }
    let firstLine = prompt.split(separator: "\n", maxSplits: 1).first.map(String.init)
    return firstLine.flatMap(oneLineText)
        ?? String(localized: LocalizedStringResource(
            "Scheduled work", table: "Shared", locale: locale, bundle: .module
        ))
}

public func scheduledEventTime(
    _ date: Date, calendar: Calendar = .current, locale: Locale = .current, now: Date = .now
) -> String {
    ChatTimeSeparator(date: date, includesDay: false).label(calendar: calendar, locale: locale, now: now)
}

public func scheduledEventAccessibilityLabel(title: String, isExpanded: Bool, locale: Locale) -> String {
    let task = String(localized: LocalizedStringResource(
        "Scheduled task", table: "Chat", locale: locale, bundle: .module
    ))
    let stateKey: String.LocalizationValue = isExpanded ? "Expanded" : "Collapsed"
    let state = String(localized: LocalizedStringResource(
        stateKey, table: "Localizable", locale: locale, bundle: .module
    )).lowercased(with: locale)
    return "\(task), \(title), \(state)"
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
                "Scheduled work", table: "Shared", locale: locale, bundle: .module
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

/// One explicit ask to move the open chat: to one message, or to
/// its end. A library "Go to chat" always makes this ask (task
/// 951), so a target that resolves to no message still moves an
/// already-open chat to the bottom instead of leaving it where it
/// was scrolled; a plain open or a refresh makes no ask at all.
/// The screen consumes the ask once.
public enum ChatScrollIntent: Equatable, Sendable {
    case message(UUID)
    case end
}

/// The scroll ask one chat open makes: a feed row's run resolves
/// to its turn or makes no ask, a library target always asks —
/// its carrying message when the transcript holds it, else the
/// end — and an open naming neither asks for nothing, so a
/// refresh never jumps (tasks 567, 914, 951).
public func chatOpenScrollIntent(
    runID: String?, libraryTarget: LibraryChatTarget?, in messages: [ChatMessage]
) -> ChatScrollIntent? {
    if let runID {
        return scheduledRunMessageID(in: messages, runID: runID).map(ChatScrollIntent.message)
    }
    guard let libraryTarget else { return nil }
    return libraryMessageID(in: messages, hexID: libraryTarget.messageID)
        .map(ChatScrollIntent.message) ?? .end
}

/// The message a library item's "Go to chat" scrolls to (task 914):
/// the carrying message the listing names, when the transcript holds
/// it. Nil for no id, an id that is not the engine's hex shape, or a
/// message the transcript does not hold, and the chat lands at its
/// end instead of stranding the owner mid-chat.
public func libraryMessageID(in messages: [ChatMessage], hexID: String?) -> UUID? {
    guard let hexID, let id = try? uuid(fromHex: hexID) else { return nil }
    return messages.first { $0.id == id }?.id
}

/// The schedule glyph a schedule's home chat carries in the chat list
/// (task 596): icon only, in a fixed trailing slot, so the chip's words no
/// longer push one row's title out of line with the next. The hosting
/// row's own VoiceOver label already says "Scheduled work"; every other
/// row keeps the same empty slot, so the titles are cut at the same place.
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
            .accessibilityLabel(Text(localized("Scheduled", table: "Chat")))
    }
}
