import SwiftUI

/// The sheet for creating a schedule, in the owner's words: what Max should
/// do, how often (once, every day, weekdays, weekly, every hour), at what
/// time or on which date, an optional goal, and whether it uses the Mac's
/// screen. The cron and the time zone are worked out here, never typed:
/// the zone is this device's, named in a caption.
struct CreateScheduleSheet: View {
    let session: SchedulesSession

    @Environment(\.dismiss) private var dismiss
    @State private var prompt = ""
    @State private var frequency: ScheduleFrequency = .daily
    @State private var time = CreateScheduleSheet.defaultTime(calendar: .current)
    @State private var weekday = scheduleCronWeekday(.now, calendar: .current)
    @State private var runAt = defaultOnceRunAt(now: .now, calendar: .current)
    @State private var goalID: String?
    @State private var needsDesktop = false
    @State private var creating = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                MaxTheme.text(localized("Create a schedule"), style: .sheetTitle)
                    .frame(maxWidth: .infinity, alignment: .center)
                    .accessibilityAddTraits(.isHeader)
                promptCard
                whenCard
                optionsCard
                notes
                buttons
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(MaxTheme.ColorToken.background.color)
        .tint(MaxTheme.ColorToken.textPrimary.color)
        .presentationDetents([.large])
        #if os(macOS)
            .frame(width: 460, height: 600)
        #endif
    }

    // MARK: - Cards

    private var promptCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(localized("What should Max do?"), style: .rowTitle)
            TextField(
                text: $prompt,
                prompt: Text(localized("For example: sum up my unread email")),
                axis: .vertical
            ) {
                Text(localized("What should Max do?"))
            }
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .lineLimit(3...8)
            .textFieldStyle(.plain)
            .padding(MaxTheme.Spacing.screenMargin)
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
        }
    }

    private var whenCard: some View {
        ScheduleFormCard {
            ScheduleFormRow(label: localized("How often")) {
                Picker(selection: $frequency) {
                    ForEach(ScheduleFrequency.allCases) { choice in
                        Text(verbatim: scheduleFrequencyLabel(choice, locale: .current)).tag(choice)
                    }
                } label: {
                    Text(localized("How often"))
                }
                .pickerStyle(.menu)
                .labelsHidden()
            }
            switch frequency {
            case .once:
                ScheduleFormDivider()
                ScheduleFormRow(label: localized("Date")) {
                    DatePicker(
                        selection: $runAt, in: Date.now...,
                        displayedComponents: [.date, .hourAndMinute]
                    ) {
                        Text(localized("Date"))
                    }
                    .labelsHidden()
                }
            case .daily, .weekdays, .weekly:
                ScheduleFormDivider()
                ScheduleFormRow(label: localized("Time")) {
                    DatePicker(selection: $time, displayedComponents: .hourAndMinute) {
                        Text(localized("Time"))
                    }
                    .labelsHidden()
                }
                if frequency == .weekly {
                    ScheduleFormDivider()
                    WeekdayChips(selection: $weekday)
                        .padding(.vertical, 12)
                }
            case .hourly:
                EmptyView()
            }
        }
    }

    private var optionsCard: some View {
        ScheduleFormCard {
            ScheduleFormRow(label: localized("Goal")) {
                Picker(selection: $goalID) {
                    Text(localized("None")).tag(String?.none)
                    ForEach(session.goals) { goal in
                        Text(verbatim: goal.title).tag(String?.some(goal.id))
                    }
                } label: {
                    Text(localized("Goal"))
                }
                .pickerStyle(.menu)
                .labelsHidden()
            }
            ScheduleFormDivider()
            Toggle(isOn: $needsDesktop) {
                MaxTheme.text(localized("Uses your Mac’s screen"), style: .body)
            }
            .tint(MaxTheme.ColorToken.statusGreen.color)
            .frame(minHeight: ScheduleFormMetrics.rowHeight)
        }
    }

    private var notes: some View {
        VStack(alignment: .leading, spacing: 4) {
            if frequency == .once, runAt <= .now {
                MaxTheme.text(localized("Pick a time in the future."), style: .caption)
            }
            MaxTheme.verbatim(scheduleTimeZoneText(.current, locale: .current), style: .caption)
            MaxTheme.text(localized("Scheduled work asks before risky actions."), style: .caption)
            if let failure = session.sheetFailure {
                ScheduleSheetFailure(message: failure)
                    .padding(.top, 8)
            }
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    private var buttons: some View {
        HStack(spacing: 12) {
            ChatCardButton(title: localized("Cancel"), fill: .surfaceMuted, ink: .textPrimary) {
                dismiss()
            }
            // Disabled reads as a muted capsule with readable words, never a faded one.
            let enabled = spec != nil && !creating
            ChatCardButton(
                title: localized("Create schedule"),
                fill: enabled ? .userBubble : .surfaceMuted,
                ink: enabled ? .background : .textTertiary
            ) {
                create()
            }
            .disabled(!enabled)
        }
    }

    // MARK: - The spec

    private func create() {
        guard let spec else { return }
        creating = true
        Task {
            let created = await session.create(spec)
            creating = false
            if created { dismiss() }
        }
    }

    /// The spec the sheet sends, or nil until it can be sent: a prompt, and
    /// for a one-off a time still in the future. New schedules ask before
    /// risky actions and name no provider, so the engine pins them to the
    /// provider it runs; they run in this device's time zone.
    private var spec: ScheduleSpec? {
        let text = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        let zone = TimeZone.current
        if frequency == .once {
            guard runAt > .now else { return nil }
        }
        let parts = Calendar.current.dateComponents([.hour, .minute], from: time)
        guard let hour = parts.hour, let minute = parts.minute else { return nil }
        return ScheduleSpec(
            goalID: goalID,
            prompt: text,
            kind: frequency.kind,
            cron: scheduleCron(frequency: frequency, hour: hour, minute: minute, weekday: weekday),
            runAt: frequency == .once ? scheduleRunAtString(runAt, timeZone: zone) : nil,
            timezone: zone.identifier,
            needsDesktop: needsDesktop,
            approvalMode: .askRisky,
            provider: nil,
            enabled: true
        )
    }

    /// A new repeating schedule starts at 09:00 today, the time most
    /// routines are set for.
    private static func defaultTime(calendar: Calendar) -> Date {
        calendar.date(bySettingHour: 9, minute: 0, second: 0, of: .now) ?? .now
    }
}
