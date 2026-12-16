import SwiftUI

/// One section header: the colored dot, when the section has rows, and the title.
struct GoalSectionHeader: View {
    let section: GoalSection

    init(section: GoalSection) {
        self.section = section
    }

    var body: some View {
        HStack(spacing: 8) {
            if let dot = section.dot, !section.goals.isEmpty {
                ZStack {
                    Circle()
                        .fill(dot.color.opacity(MaxTheme.Spacing.sectionDotOpacity))
                        .frame(
                            width: MaxTheme.Spacing.sectionDotContainer,
                            height: MaxTheme.Spacing.sectionDotContainer
                        )
                    Circle()
                        .fill(dot.color)
                        .frame(
                            width: MaxTheme.Spacing.sectionDotSize,
                            height: MaxTheme.Spacing.sectionDotSize
                        )
                }
                .accessibilityHidden(true)
            }
            MaxTheme.verbatim(section.title, style: .rowTitle)
                .accessibilityAddTraits(.isHeader)
        }
    }
}

/// One goal row: the square checkbox, the title, the progress note and the
/// trailing options menu. The checkbox and the menu draw at 24 and 20 pt but
/// answer to a 44 pt square each, without moving the glyphs off the margins.
struct GoalRow: View {
    let goal: Goal
    let depth: Int
    let isChanging: Bool
    let onToggle: () -> Void
    let onDiscuss: () -> Void
    let onAddSubgoal: (() -> Void)?
    let onDetach: (() -> Void)?
    let onEdit: () -> Void
    let onDelete: () -> Void

    /// How far a 44 pt hit square reaches past a glyph of `size` on each side.
    private static func hitOutset(_ size: CGFloat) -> CGFloat {
        (MaxTheme.Spacing.minTouchTarget - size) / 2
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Button(action: onToggle) {
                GoalCheckbox(isDone: goal.status == .done)
                    .frame(
                        width: MaxTheme.Spacing.minTouchTarget,
                        height: MaxTheme.Spacing.minTouchTarget
                    )
                    .contentShape(Rectangle())
            }
            .buttonStyle(.maxPlain)
            .padding(-Self.hitOutset(MaxTheme.Spacing.rowIconSize))
            .accessibilityLabel(toggleLabel)
            .accessibilityIdentifier("goal-checkbox-\(goal.id)")
            .disabled(isChanging)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(goal.title, style: .rowTitle)
                MaxTheme.verbatim(subtitle, style: .rowSubtitle)
                    .lineLimit(2)
            }
            Spacer(minLength: 8)
            options
        }
        // The layout keeps useful text width even for a deeply nested tree.
        .padding(.leading, CGFloat(min(depth, 4)) * 14)
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .maxRowHover()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("goal-row-\(goal.id)")
    }

    private var options: some View {
        Menu {
            Button(action: onDiscuss) { Text("Discuss in chat", tableName: "Goals", bundle: .module) }
                .accessibilityIdentifier("goal-discuss")
            Button(action: onToggle) {
                Text(goal.status == .done ? localized("Undo completion", table: "Goals") : localized("Mark done", table: "Goals"))
            }
            .disabled(isChanging)
            .accessibilityIdentifier("goal-completion")
            if let onAddSubgoal {
                Button(action: onAddSubgoal) { Text("Add subgoal", tableName: "Goals", bundle: .module) }
                    .accessibilityIdentifier("goal-add-subgoal")
            }
            if let onDetach {
                Button(action: onDetach) { Text("Detach subgoal", tableName: "Goals", bundle: .module) }
                    .disabled(isChanging)
                    .accessibilityIdentifier("goal-detach-subgoal")
            }
            Button(action: onEdit) { Text("Edit", tableName: "Shared", bundle: .module) }
            Button(role: .destructive, action: onDelete) { Text("Delete", tableName: "Shared", bundle: .module) }
                .accessibilityIdentifier("goal-delete")
        } label: {
            MaxIcon.moreVertical.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(
                    width: MaxTheme.Spacing.minTouchTarget,
                    height: MaxTheme.Spacing.minTouchTarget
                )
                .contentShape(Rectangle())
        }
        .menuIndicator(.hidden)
        .buttonStyle(.maxPlain)
        .padding(-Self.hitOutset(20))
        .accessibilityLabel(Text(localized("Options for \(goal.title)", table: "Shared")))
        .accessibilityIdentifier("goal-options-\(goal.id)")
    }

    /// The progress note, or the category when the agent left no note yet.
    private var subtitle: String {
        if !goal.progressNote.isEmpty { return goal.progressNote }
        return GoalCategory(rawValue: goal.category)?.label ?? goal.category
    }

    private var toggleLabel: String {
        goal.status == .done
            ? String(localized: "Mark \(goal.title) as not done", table: "Goals", bundle: .module)
            : String(localized: "Mark \(goal.title) as done", table: "Goals", bundle: .module)
    }
}

/// The square goal checkbox: 24 pt, radius 6, 1.5 pt stroke.
struct GoalCheckbox: View {
    let isDone: Bool

    var body: some View {
        RoundedRectangle(cornerRadius: 6, style: .continuous)
            .strokeBorder(
                isDone
                    ? MaxTheme.ColorToken.textPrimary.color
                    : MaxTheme.ColorToken.controlStroke.color,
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

/// One "Create a goal" row: the category glyph in `textSecondary` in the
/// 40 pt icon column, the label, and a trailing `plus`; 56 pt tall.
struct GoalCategoryRow: View {
    let category: GoalCategory
    let onCreate: () -> Void

    var body: some View {
        Button(action: onCreate) {
            HStack(spacing: 0) {
                glyph(category.icon, color: .textSecondary)
                    .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                MaxTheme.verbatim(category.label, style: .body)
                Spacer(minLength: 8)
                glyph(.plus, color: .textSecondary)
            }
            .frame(minHeight: GoalCategoryRow.height)
            .contentShape(Rectangle())
            .maxRowHover()
        }
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text(localized("Create a goal: \(category.label)", table: "Goals")))
        .accessibilityIdentifier("goal-category-\(category.rawValue)")
    }

    private static let height: CGFloat = 56

    private func glyph(_ icon: MaxIcon, color: MaxTheme.ColorToken) -> some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(color.color)
    }
}

/// The goal categories from `docs/design/goals.md`, for the create rows and the
/// create and edit sheets.
enum GoalCategory: String, CaseIterable, Identifiable {
    case health = "Health"
    case relationships = "Relationships"
    case money = "Money"
    case career = "Career"
    case interests = "Interests"
    case productivity = "Productivity"
    case somethingElse = "Something else"

    var id: String { rawValue }

    /// The category as the owner reads it, from the MaxKit catalog.
    var label: String {
        switch self {
        case .health: return String(localized: "Health", table: "Goals", bundle: .module)
        case .relationships: return String(localized: "Relationships", table: "Goals", bundle: .module)
        case .money: return String(localized: "Money", table: "Goals", bundle: .module)
        case .career: return String(localized: "Career", table: "Goals", bundle: .module)
        case .interests: return String(localized: "Interests", table: "Goals", bundle: .module)
        case .productivity: return String(localized: "Productivity", table: "Goals", bundle: .module)
        case .somethingElse: return String(localized: "Something else", table: "Goals", bundle: .module)
        }
    }

    var icon: MaxIcon {
        switch self {
        case .health: return .heart
        case .relationships: return .users
        case .money: return .dollarSign
        case .career: return .building
        case .interests: return .palette
        case .productivity: return .laptop
        case .somethingElse: return .circleDot
        }
    }
}
