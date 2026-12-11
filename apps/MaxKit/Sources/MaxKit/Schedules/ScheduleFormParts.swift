import SwiftUI

/// The measures of the create-schedule form.
enum ScheduleFormMetrics {
    /// One labelled control row, above the 44 pt touch target.
    static let rowHeight: CGFloat = 52
    static let chipSpacing: CGFloat = 4
}

/// A grouped `surface` card for form rows, as in Settings.
struct ScheduleFormCard<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            content()
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }
}

/// One form row: the label on the left, its control on the right.
struct ScheduleFormRow<Control: View>: View {
    let label: LocalizedStringResource
    @ViewBuilder let control: () -> Control

    var body: some View {
        HStack(spacing: 12) {
            MaxTheme.text(label, style: .body)
            Spacer(minLength: 8)
            control()
        }
        .frame(minHeight: ScheduleFormMetrics.rowHeight)
    }
}

/// The hairline between two rows of one card.
struct ScheduleFormDivider: View {
    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1)
    }
}

/// The seven weekdays as equal chips in the calendar's week order; the
/// chosen one is filled with the ink of the owner's bubble.
struct WeekdayChips: View {
    @Binding var selection: Int

    var body: some View {
        HStack(spacing: ScheduleFormMetrics.chipSpacing) {
            ForEach(scheduleWeekdays(calendar: .current, locale: .current)) { day in
                let chosen = day.cronValue == selection
                Button {
                    selection = day.cronValue
                } label: {
                    MaxTheme.verbatim(day.shortName, style: .namePill, color: chosen ? .background : .textPrimary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
                        .background(
                            (chosen ? MaxTheme.ColorToken.userBubble : MaxTheme.ColorToken.surfaceMuted).color,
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

/// A refused create under the form: the alert glyph and the sentence, in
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
