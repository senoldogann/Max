import SwiftUI

/// One schedule row: the kind glyph in the 40 pt icon column; when it runs
/// in plain words ("Weekdays at 09:00") as the title, the prompt's first
/// line under it, then the next run and how the last one went, or why it
/// cannot run, and "Max created this" on a schedule Max made; an on/off
/// switch; and the ellipsis menu with how risky
/// actions run (ask first, or run without asking behind a device proof)
/// and delete. Tapping the words opens the editor.
struct ScheduleRow: View {
    let schedule: Schedule
    let now: Date
    let onEdit: () -> Void
    let onEnabled: (Bool) -> Void
    let onApprovalMode: (ApprovalMode) -> Void
    let onDelete: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 8) {
            Button(action: onEdit) {
                HStack(alignment: .top, spacing: 12) {
                    glyph
                    words
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(MaxPressedOpacityStyle())
            .accessibilityHint(Text(localized("Opens the schedule to edit it", table: "Schedules")))
            // VoiceOver reads the switch by when the schedule runs.
            Toggle(isOn: enabled) {
                Text(verbatim: scheduleWhenText(schedule, calendar: .current, locale: .current))
            }
            .toggleStyle(.maxSwitch)
            .labelsHidden()
            menu
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .maxRowHover()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("schedule-row-\(schedule.id)")
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.verbatim(scheduleWhenText(schedule, calendar: .current, locale: .current), style: .rowTitle)
                .lineLimit(2)
            MaxTheme.verbatim(activityPromptTitle(schedule.prompt), style: .rowSubtitle)
                .lineLimit(1)
            if let status = scheduleStatusText(schedule, now: now, calendar: .current, locale: .current) {
                MaxTheme.verbatim(status, style: .caption)
            }
            if scheduleIsHighToken(schedule) {
                ScheduleHighTokenLabel()
            }
            if schedule.createdByMax {
                MaxTheme.text(localized("Max created this", table: "Schedules"), style: .caption)
                    .accessibilityIdentifier("schedule.createdByMax")
            }
            if let blockedLine = scheduleBlockedLine(schedule.blocked, locale: .current) {
                MaxTheme.verbatim(blockedLine, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .multilineTextAlignment(.leading)
        .accessibilityElement(children: .combine)
    }

    /// The switch's state; flipping it asks the session to pause or resume.
    private var enabled: Binding<Bool> {
        Binding(
            get: { schedule.enabled },
            set: { isOn in
                if isOn != schedule.enabled { onEnabled(isOn) }
            }
        )
    }

    private var menu: some View {
        Menu {
            Picker(selection: approvalMode) {
                Text(localized("Ask before risky actions", table: "Schedules")).tag(ApprovalMode.askRisky)
                Text(localized("Run without asking", table: "Schedules")).tag(ApprovalMode.fullAuto)
            } label: {
                Text(localized("Risky actions", table: "Schedules"))
            }
            .pickerStyle(.inline)
            Divider()
            Button(role: .destructive, action: onDelete) { Text("Delete", tableName: "Shared", bundle: .module) }
                .accessibilityIdentifier("schedule-delete")
        } label: {
            MaxIcon.more.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
                // The glyph is the menu's only content, so the label goes on
                // it: iOS builds the menu button's element from its label
                // view, and a label on the menu alone left it unspoken.
                .accessibilityLabel(menuLabel)
        }
        .menuIndicator(.hidden)
        .buttonStyle(.maxPlain)
        // The 44 pt target reaches past the row's text column on the right.
        .padding(.trailing, -10)
        .accessibilityLabel(menuLabel)
        .accessibilityIdentifier("schedule-options-\(schedule.id)")
    }

    /// "Options for Check the inbox", read for the ellipsis menu.
    private var menuLabel: Text {
        Text(localized("Options for \(activityPromptTitle(schedule.prompt))", table: "Shared"))
    }

    /// The menu's checkmarked choice; choosing the other mode asks the
    /// session to change it, behind a device proof when it loosens.
    private var approvalMode: Binding<ApprovalMode> {
        Binding(
            get: { schedule.approvalMode },
            set: { mode in
                if mode != schedule.approvalMode { onApprovalMode(mode) }
            }
        )
    }

    /// The kind glyph, centered in the 40 pt icon column; a one-off
    /// calendar carries the yellow clock badge with a dark clock, which
    /// reads on the yellow in both appearances.
    private var glyph: some View {
        scheduleGlyph(schedule).image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .overlay(alignment: .bottomTrailing) {
                if schedule.kind == .once {
                    MaxIcon.clockThree.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 9, height: 9)
                        .foregroundStyle(MaxTheme.ColorToken.onBadge.color)
                        .frame(width: 14, height: 14)
                        .background(MaxTheme.ColorToken.badgeYellow.color, in: Circle())
                        .offset(x: 4, y: 4)
                }
            }
            .frame(width: MaxTheme.Spacing.rowIconColumn)
            .accessibilityHidden(true)
    }
}

/// The high-token mark a schedule row and its editor share: the alert
/// glyph in `destructive` beside the words in `caption`, so the mark
/// reads as a warning without painting the row red. VoiceOver reads
/// the words; the glyph is decorative.
struct ScheduleHighTokenLabel: View {
    /// The row's id by default; the editor passes its own so a UI
    /// test can tell the two marks apart.
    var accessibilityIdentifier = "schedule.highToken"

    var body: some View {
        HStack(spacing: 4) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.text(localized("High-token task", table: "Schedules"), style: .caption)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}
