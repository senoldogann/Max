import SwiftUI

/// The measures of the schedule editor.
enum ScheduleFormMetrics {
    /// One labelled control row, above the 44 pt touch target.
    static let rowHeight: CGFloat = MaxTheme.Spacing.settingsRowHeight
    static let chipSpacing: CGFloat = 4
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

/// The seven weekdays as equal chips in the calendar's week order; each
/// one toggles, and a chosen one is filled with the ink of the owner's
/// bubble. An unchosen chip sits inset in the card's page color,
/// `groupedBackground`: `surfaceMuted` is the card's own color in dark
/// mode, so a chip filled with it would vanish there.
struct WeekdayChips: View {
    @Binding var selection: Set<Int>

    /// The chip's fill: the owner's ink when chosen, else the page color.
    static func fill(chosen: Bool) -> MaxTheme.ColorToken {
        chosen ? .userBubble : .groupedBackground
    }

    var body: some View {
        HStack(spacing: ScheduleFormMetrics.chipSpacing) {
            ForEach(scheduleWeekdays(calendar: .current, locale: .current)) { day in
                let chosen = selection.contains(day.cronValue)
                Button {
                    if chosen {
                        selection.remove(day.cronValue)
                    } else {
                        selection.insert(day.cronValue)
                    }
                } label: {
                    MaxTheme.verbatim(day.shortName, style: .namePill, color: chosen ? .background : .textPrimary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
                        .background(
                            Self.fill(chosen: chosen).color,
                            in: Capsule()
                        )
                        .contentShape(Capsule())
                }
                .buttonStyle(MaxPressedOpacityStyle())
                .accessibilityAddTraits(chosen ? [.isSelected] : [])
            }
        }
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
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(message, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}
