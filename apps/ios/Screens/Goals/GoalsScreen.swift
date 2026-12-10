import SwiftUI
import MaxKit

/// Goals: the "Tracking" and "Goals" sections, the checkbox rows, and "Create a goal"
/// with its categories. See `docs/design.md`, "Screens and components → Goals".
struct GoalsScreen: View {

    let avatarState: AvatarState
    let onMenu: () -> Void
    let onContext: () -> Void

    var body: some View {
        ScreenChrome(
            avatarState: avatarState,
            contextIcon: .more,
            contextLabel: "Open the profile",
            onMenu: onMenu,
            onContext: onContext
        ) {
            MaxTheme.text("Goals", style: .screenTitle)
            VStack(alignment: .leading, spacing: 4) {
                SectionHeader(title: "Tracking", dot: .statusGreen)
                trackingRows
            }
            VStack(alignment: .leading, spacing: 4) {
                SectionHeader(title: "Goals", dot: .statusBlue)
                goalRows
            }
            createGoalSection
        }
    }

    private var trackingRows: some View {
        VStack(spacing: 0) {
            ForEach(SampleData.tracking) { goal in
                GoalRow(goal: goal)
                if goal.id != SampleData.tracking.last?.id {
                    RowDivider()
                }
            }
        }
    }

    private var goalRows: some View {
        VStack(spacing: 0) {
            ForEach(SampleData.goals) { goal in
                GoalRow(goal: goal)
                if goal.id != SampleData.goals.last?.id {
                    RowDivider()
                }
            }
        }
    }

    private var createGoalSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.text("Create a goal", style: .sectionHeader)
            VStack(spacing: 0) {
                ForEach(SampleData.goalCategories) { category in
                    Button {
                        // The goal editor lands with the Goals API.
                    } label: {
                        HStack(spacing: 12) {
                            category.icon.image
                                .renderingMode(.template)
                                .resizable()
                                .scaledToFit()
                                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                                .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                            MaxTheme.text(category.title, style: .body)
                            Spacer(minLength: 8)
                            MaxIcon.plus.image
                                .renderingMode(.template)
                                .resizable()
                                .scaledToFit()
                                .frame(width: 20, height: 20)
                                .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                        }
                        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Create a \(category.title) goal")
                    if category.id != SampleData.goalCategories.last?.id {
                        RowDivider()
                    }
                }
            }
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
        }
    }
}

/// One goal row: the square checkbox, the title and the subtitle, and the options button.
struct GoalRow: View {

    let goal: SampleData.Goal

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            GoalCheckbox(isDone: goal.isDone)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(goal.title, style: .rowTitle)
                MaxTheme.text(goal.subtitle, style: .rowSubtitle)
            }
            Spacer(minLength: 8)
            Button {
                // The goal actions land with the Goals API.
            } label: {
                MaxIcon.more.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Options for \(goal.title)")
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .contain)
    }
}

/// The square goal checkbox: 24 pt, radius 6, 1.5 pt stroke.
struct GoalCheckbox: View {

    let isDone: Bool

    var body: some View {
        RoundedRectangle(cornerRadius: 6, style: .continuous)
            .strokeBorder(
                isDone ? MaxTheme.ColorToken.textPrimary.color : MaxTheme.ColorToken.controlStroke.color,
                lineWidth: 1.5
            )
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .overlay {
                if isDone {
                    MaxIcon.check.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                }
            }
            .accessibilityHidden(true)
    }
}
