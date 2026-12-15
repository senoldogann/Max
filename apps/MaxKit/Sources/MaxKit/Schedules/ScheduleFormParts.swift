import SwiftUI

/// The measures of the schedule editor.
enum ScheduleFormMetrics {
    /// One labelled control row, above the 44 pt touch target.
    static let rowHeight: CGFloat = MaxTheme.Spacing.settingsRowHeight
    static let chipSpacing: CGFloat = 4
    /// Space above and below a chip's name, so a descender never touches the
    /// capsule edge at the largest text sizes (task 306 follow-up).
    static let chipVerticalPadding: CGFloat = 4
}

/// A grouped card for form rows, as in Settings: `groupedSurface` on the
/// sheet's `groupedBackground`, radius 24.
struct ScheduleFormCard<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            content()
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.groupedSurface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }
}

/// One form row: the label on the left, its control on the right. At the
/// accessibility text sizes the two no longer fit side by side, so the
/// control goes under its label instead of running over the next row.
struct ScheduleFormRow<Control: View>: View {
    let label: LocalizedStringResource
    @ViewBuilder let control: () -> Control
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 4) {
                    MaxTheme.text(label, style: .body)
                    control()
                }
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack(spacing: 12) {
                    MaxTheme.text(label, style: .body)
                    Spacer(minLength: 8)
                    control()
                }
            }
        }
        .frame(minHeight: ScheduleFormMetrics.rowHeight)
    }
}

/// The hairline between two rows of one card.
struct ScheduleFormDivider: View {
    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.groupedSeparator.color)
            .frame(height: 1)
    }
}

/// How the weekday chips lay out for a text size: one row of short names
/// at the default sizes, and wrapped full names at the accessibility
/// sizes, where a short name no longer fits a chip and read as "…"
/// (task 306). The rule is pure so a test can pin it without a screen.
public enum ScheduleWeekdayChipLayout: Equatable, Sendable {
    /// One row of short names, the editor's default.
    case singleRow
    /// One full name per line, down the card.
    case verticalList

    public static func forTextSize(_ size: DynamicTypeSize) -> ScheduleWeekdayChipLayout {
        size.isAccessibilitySize ? .verticalList : .singleRow
    }
}

/// The seven weekdays as chips in the calendar's week order; each one
/// toggles, and a chosen one is filled with the ink of the owner's bubble.
/// An unchosen chip sits inset in the card's page color,
/// `groupedBackground`: `surfaceMuted` is the card's own color in dark
/// mode, so a chip filled with it would vanish there.
///
/// At the accessibility text sizes the chips go down the card one per
/// line with the full day names, so every day stays readable and tappable
/// where a single row of short names truncated to "…".
struct WeekdayChips: View {
    @Binding var selection: Set<Int>
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// The chip's fill: the owner's ink when chosen, else the page color.
    static func fill(chosen: Bool) -> MaxTheme.ColorToken {
        chosen ? .userBubble : .groupedBackground
    }

    var body: some View {
        switch ScheduleWeekdayChipLayout.forTextSize(dynamicTypeSize) {
        case .singleRow:
            HStack(spacing: ScheduleFormMetrics.chipSpacing) {
                ForEach(days) { day in
                    chip(day, name: day.shortName, wraps: false)
                }
            }
        case .verticalList:
            VStack(alignment: .leading, spacing: ScheduleFormMetrics.chipSpacing) {
                ForEach(days) { day in
                    chip(day, name: day.fullName, wraps: true)
                }
            }
        }
    }

    private var days: [ScheduleWeekday] {
        scheduleWeekdays(calendar: .current, locale: .current)
    }

    /// One chip. In the single row a name never wraps and shrinks a little
    /// if it must; in the vertical list the full name may take two lines
    /// and the chip grows with it, so nothing is cut.
    private func chip(_ day: ScheduleWeekday, name: String, wraps: Bool) -> some View {
        let chosen = selection.contains(day.cronValue)
        return Button {
            if chosen {
                selection.remove(day.cronValue)
            } else {
                selection.insert(day.cronValue)
            }
        } label: {
            MaxTheme.verbatim(name, style: .namePill, color: chosen ? .background : .textPrimary)
                .lineLimit(wraps ? nil : 1)
                .minimumScaleFactor(wraps ? 1 : 0.8)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, wraps ? MaxTheme.Spacing.screenMargin : 0)
                .padding(.vertical, ScheduleFormMetrics.chipVerticalPadding)
                .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
                .modifier(ScheduleChipGlass(chosen: chosen))
                .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityAddTraits(chosen ? [.isSelected] : [])
        // The day's number rather than its word, so a test or a screenshot
        // in another language still names the same chip.
        .accessibilityIdentifier("weekday-chip-\(day.cronValue)")
    }
}

/// A refused save under the form: the alert glyph and the sentence, in
/// `caption` `textSecondary`, never red text.
struct ScheduleSheetFailure: View {
    let message: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(message, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}
/// One weekday chip's glass: the chosen day is prominent glass tinted
/// `userBubble`, the rest plain glass over the grouped card.
private struct ScheduleChipGlass: ViewModifier {
    let chosen: Bool

    func body(content: Content) -> some View {
        if chosen {
            content.maxProminentGlassSurface(
                Capsule(), tint: MaxTheme.ColorToken.userBubble.color
            )
        } else {
            content.maxGlassSurface(Capsule(), fill: .groupedBackground)
        }
    }
}
