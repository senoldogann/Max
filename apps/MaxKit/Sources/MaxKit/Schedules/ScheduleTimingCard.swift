import SwiftUI

/// The editor's "when" card: how often in plain words, then only what that
/// choice needs. Every day and Weekdays ask for a time; Weekly adds the day
/// chips; Monthly adds the day of the month; Once asks for a date and a
/// time. A cron made elsewhere that fits none of these reads as "Custom"
/// with its plain description, read-only, until another choice replaces it.
struct ScheduleTimingCard: View {
    @Binding var draft: ScheduleDraft

    var body: some View {
        ScheduleFormCard {
            ScheduleFormRow(label: localized("Repeat")) {
                Picker(selection: $draft.repeats) {
                    ForEach(repeatChoices) { choice in
                        Text(verbatim: scheduleRepeatLabel(choice, locale: .current)).tag(choice)
                    }
                } label: {
                    Text(localized("Repeat"))
                }
                .pickerStyle(.menu)
                .labelsHidden()
            }
            details
        }
    }

    @ViewBuilder
    private var details: some View {
        switch draft.repeats {
        case .daily, .weekdays:
            ScheduleFormDivider()
            timeRow
        case .weekly:
            ScheduleFormDivider()
            WeekdayChips(selection: $draft.weekdays)
                .padding(.vertical, 12)
            ScheduleFormDivider()
            timeRow
        case .monthly:
            ScheduleFormDivider()
            dayOfMonthRow
            ScheduleFormDivider()
            timeRow
        case .once:
            ScheduleFormDivider()
            onceRow
        case .custom:
            ScheduleFormDivider()
            customRow
        }
    }

    /// The editor's choices, plus "Custom" only while a custom cron is
    /// there to keep.
    private var repeatChoices: [ScheduleRepeat] {
        draft.customCron == nil ? ScheduleRepeat.choices : ScheduleRepeat.choices + [.custom]
    }

    private var timeRow: some View {
        ScheduleFormRow(label: localized("Time")) {
            DatePicker(selection: time, displayedComponents: .hourAndMinute) {
                Text(localized("Time"))
            }
            .labelsHidden()
        }
    }

    private var dayOfMonthRow: some View {
        ScheduleFormRow(label: localized("Day of the month")) {
            Picker(selection: $draft.dayOfMonth) {
                // Up to the 28th, so it runs every month; a later day made
                // elsewhere stays on offer.
                ForEach(1...max(28, draft.dayOfMonth), id: \.self) { day in
                    Text(localized("Day \(day)")).tag(day)
                }
            } label: {
                Text(localized("Day of the month"))
            }
            .pickerStyle(.menu)
            .labelsHidden()
        }
    }

    private var onceRow: some View {
        ScheduleFormRow(label: localized("Date")) {
            DatePicker(selection: $draft.runAt, in: Date.now..., displayedComponents: [.date, .hourAndMinute]) {
                Text(localized("Date"))
            }
            .labelsHidden()
        }
    }

    private var customRow: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.verbatim(cronSubtitle(draft.customCron, locale: .current), style: .body)
            MaxTheme.text(localized("Set up elsewhere. Pick another repeat to replace it."), style: .caption)
        }
        .frame(maxWidth: .infinity, minHeight: ScheduleFormMetrics.rowHeight, alignment: .leading)
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
    }

    /// The time of day as a date today, for the time picker.
    private var time: Binding<Date> {
        Binding(
            get: {
                Calendar.current.date(bySettingHour: draft.hour, minute: draft.minute, second: 0, of: .now) ?? .now
            },
            set: { date in
                let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
                draft.hour = parts.hour ?? draft.hour
                draft.minute = parts.minute ?? draft.minute
            }
        )
    }
}
