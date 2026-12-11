import SwiftUI

/// The Goals screen: the "Tracking" and "Goals" sections from maxd, the
/// checkbox rows, the collapsed "Done" disclosure, and "Create a goal" with
/// its category rows. See `docs/design.md`, "Screens and components → Goals".
public struct GoalsScreen: View {
    @Bindable private var session: GoalsSession
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    @State private var creatingCategory: GoalCategory?
    @State private var editingGoal: Goal?
    @State private var deletingGoal: Goal?
    @State private var showDone = false

    public init(session: GoalsSession) {
        self.session = session
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                MaxTheme.text(localized("Goals"), style: .screenTitle)
                if let failure = session.failure, !session.goals.isEmpty {
                    MaxInlineError(message: failure, action: retry)
                }
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .refreshable { await session.load() }
        .task { await session.load() }
        .sheet(item: $creatingCategory) { category in
            CreateGoalSheet(session: session, category: category)
        }
        .sheet(item: $editingGoal) { goal in
            EditGoalSheet(session: session, goal: goal)
        }
        .confirmationDialog(
            "Delete this goal?",
            isPresented: deleteConfirmationPresented,
            titleVisibility: .visible,
            presenting: deletingGoal
        ) { goal in
            Button(role: .destructive) {
                Task { await session.delete(goal) }
            } label: {
                Text("Delete", bundle: .module)
            }
            Button(role: .cancel) {} label: { Text("Cancel", bundle: .module) }
        } message: { goal in
            Text("\(goal.title) will be deleted.")
        }
    }

    private var deleteConfirmationPresented: Binding<Bool> {
        Binding(
            get: { deletingGoal != nil },
            set: { isPresented in
                if !isPresented { deletingGoal = nil }
            }
        )
    }

    @ViewBuilder
    private var content: some View {
        if session.isLoading && session.goals.isEmpty {
            ProgressView()
                .frame(maxWidth: .infinity, alignment: .center)
                .accessibilityLabel(Text(localized("Loading goals")))
        } else if let failure = session.failure, session.goals.isEmpty {
            MaxStateView(
                icon: .alert, title: localized("Couldn’t load goals"), failure: failure,
                action: retry
            )
        } else {
            ForEach(session.sections) { section in
                sectionView(section)
            }
            Rectangle()
                .fill(MaxTheme.ColorToken.separator.color)
                .frame(height: 1)
                .accessibilityHidden(true)
            createSection
        }
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again"), isRunning: session.isLoading) {
            Task { await session.load() }
        }
    }

    @ViewBuilder
    private func sectionView(_ section: GoalSection) -> some View {
        if section.kind == .done {
            DisclosureGroup(isExpanded: $showDone) {
                VStack(spacing: 0) {
                    ForEach(section.goals) { goal in
                        goalRow(goal)
                    }
                }
            } label: {
                MaxTheme.verbatim(section.title, style: .rowTitle)
            }
            .tint(Color(pair: appearance.tokens.accent))
        } else {
            VStack(alignment: .leading, spacing: 4) {
                GoalSectionHeader(section: section)
                if section.goals.isEmpty {
                    MaxTheme.text(localized("Nothing is tracked yet"), style: .rowSubtitle)
                } else {
                    VStack(spacing: 0) {
                        ForEach(section.goals) { goal in
                            goalRow(goal)
                        }
                    }
                }
            }
        }
    }

    private func goalRow(_ goal: Goal) -> GoalRow {
        GoalRow(
            goal: goal,
            onToggle: { Task { await session.toggle(goal) } },
            onEdit: { editingGoal = goal },
            onDelete: { deletingGoal = goal }
        )
    }

    private var createSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(localized("Create a goal"), style: .rowTitle)
            MaxTheme.text(
                localized("Pick a category and tell me a little about what you want. I'll make a plan that grows with you."),
                style: .rowSubtitle
            )
            VStack(spacing: 0) {
                ForEach(GoalCategory.allCases) { category in
                    categoryRow(category)
                }
            }
        }
    }

    private func categoryRow(_ category: GoalCategory) -> some View {
        Button {
            creatingCategory = category
        } label: {
            HStack(spacing: 0) {
                category.icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(
                        width: MaxTheme.Spacing.rowIconSize,
                        height: MaxTheme.Spacing.rowIconSize
                    )
                    .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                MaxTheme.verbatim(category.label, style: .body)
                Spacer(minLength: 8)
                MaxIcon.plus.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(
                        width: MaxTheme.Spacing.rowIconSize,
                        height: MaxTheme.Spacing.rowIconSize
                    )
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
            }
            .frame(minHeight: 64)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(localized("Create a goal: \(category.label)")))
    }
}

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
        }
    }
}

/// One goal row: the square checkbox, the title, the progress note and the
/// trailing ellipsis menu.
struct GoalRow: View {
    let goal: Goal
    let onToggle: () -> Void
    let onEdit: () -> Void
    let onDelete: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Button(action: onToggle) {
                GoalCheckbox(isDone: goal.status == .done)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(toggleLabel)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(goal.title, style: .rowTitle)
                MaxTheme.verbatim(subtitle, style: .rowSubtitle)
                    .lineLimit(2)
            }
            Spacer(minLength: 8)
            Menu {
                Button(action: onEdit) { Text("Edit", bundle: .module) }
                Button(role: .destructive, action: onDelete) { Text("Delete", bundle: .module) }
            } label: {
                MaxIcon.more.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .contentShape(Rectangle())
            }
            .menuIndicator(.hidden)
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Options for \(goal.title)")))
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .contain)
    }

    /// The progress note, or the category when the agent left no note yet.
    private var subtitle: String {
        if !goal.progressNote.isEmpty { return goal.progressNote }
        return GoalCategory(rawValue: goal.category)?.label ?? goal.category
    }

    private var toggleLabel: String {
        goal.status == .done
            ? String(localized: "Mark \(goal.title) as not done", bundle: .module)
            : String(localized: "Mark \(goal.title) as done", bundle: .module)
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

/// The goal categories from `docs/design.md`, for the create rows and the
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
        case .health: return String(localized: "Health", bundle: .module)
        case .relationships: return String(localized: "Relationships", bundle: .module)
        case .money: return String(localized: "Money", bundle: .module)
        case .career: return String(localized: "Career", bundle: .module)
        case .interests: return String(localized: "Interests", bundle: .module)
        case .productivity: return String(localized: "Productivity", bundle: .module)
        case .somethingElse: return String(localized: "Something else", bundle: .module)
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
