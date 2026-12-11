import SwiftUI

/// One schedule row: the kind glyph in the 40 pt icon column, the prompt on
/// one line, when it runs, "Paused" or why it cannot run, and the trailing
/// ellipsis menu. The menu holds everything else: pause or resume, how
/// risky actions run (ask first, or run without asking behind a device
/// proof), and delete, so the row keeps its width for the words.
struct ScheduleRow: View {
    let schedule: Schedule
    let subtitle: String
    let onEnabled: (Bool) -> Void
    let onApprovalMode: (ApprovalMode) -> Void
    let onDelete: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            glyph
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(schedule.prompt, style: .rowTitle)
                    .lineLimit(1)
                MaxTheme.verbatim(subtitle, style: .rowSubtitle)
                if !schedule.enabled {
                    MaxTheme.text(localized("Paused"), style: .caption)
                }
                if let blockedLine = scheduleBlockedLine(schedule.blocked, locale: .current) {
                    MaxTheme.verbatim(blockedLine, style: .caption)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            menu
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .contain)
    }

    private var menu: some View {
        Menu {
            Button {
                onEnabled(!schedule.enabled)
            } label: {
                Text(schedule.enabled ? localized("Pause") : localized("Resume"))
            }
            Picker(selection: approvalMode) {
                Text(localized("Ask before risky actions")).tag(ApprovalMode.askRisky)
                Text(localized("Run without asking")).tag(ApprovalMode.fullAuto)
            } label: {
                Text(localized("Risky actions"))
            }
            .pickerStyle(.inline)
            Divider()
            Button(role: .destructive, action: onDelete) { Text("Delete", bundle: .module) }
        } label: {
            MaxIcon.more.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxTheme.Spacing.minTouchTarget, height: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
        }
        .menuIndicator(.hidden)
        .buttonStyle(.plain)
        // The 44 pt target reaches past the row's text column on the right
        // and sits level with the title.
        .padding(.top, -10)
        .padding(.trailing, -10)
        .accessibilityLabel(Text(localized("Options for \(activityPromptTitle(schedule.prompt))")))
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
