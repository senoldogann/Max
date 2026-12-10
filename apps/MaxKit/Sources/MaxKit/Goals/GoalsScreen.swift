import SwiftUI

/// The Goals screen: the "Tracking" and "Goals" sections from maxd, the
/// checkbox rows, and "Create a goal". See `docs/design.md`, "Screens and
/// components → Goals".
public struct GoalsScreen: View {
    @Bindable private var session: GoalsSession
    @State private var showCreate = false
    @State private var editingGoal: Goal?
    @State private var deletingGoal: Goal?

    public init(session: GoalsSession) {
        self.session = session
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                MaxTheme.text("Goals", style: .screenTitle)
                content
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .background(MaxTheme.ColorToken.background.color)
        .task { await session.load() }
        .sheet(isPresented: $showCreate) {
            CreateGoalSheet(session: session)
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
            Button("Delete", role: .destructive) {
                Task { await session.delete(goal) }
            }
            Button("Cancel", role: .cancel) {}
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
                .accessibilityLabel("Loading goals")
        } else if let failure = session.failure, session.goals.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                MaxTheme.text(failure, style: .body, color: .destructive)
                    .textSelection(.enabled)
                Button("Try again") {
                    Task { await session.load() }
                }
            }
        } else {
            ForEach(session.sections) { section in
                VStack(alignment: .leading, spacing: 4) {
                    GoalSectionHeader(section: section)
                    VStack(spacing: 0) {
                        ForEach(section.goals) { goal in
                            GoalRow(
                                goal: goal,
                                onToggle: { Task { await session.toggle(goal) } },
                                onEdit: { editingGoal = goal },
                                onDelete: { deletingGoal = goal }
                            )
                        }
                    }
                }
            }
            createRow
            if let failure = session.failure {
                MaxTheme.text(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
        }
    }

    private var createRow: some View {
        Button {
            showCreate = true
        } label: {
            HStack(spacing: 12) {
                MaxIcon.plus.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(
                        width: MaxTheme.Spacing.rowIconSize,
                        height: MaxTheme.Spacing.rowIconSize
                    )
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                // The plus sits in the checkbox column, so the label lines up with the goal titles.
                MaxTheme.text("Create a goal", style: .body)
                Spacer(minLength: 8)
            }
            .padding(.vertical, MaxTheme.Spacing.listRowVertical)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Create a goal")
    }
}

/// One section header: the colored dot and the uppercase title.
struct GoalSectionHeader: View {
    let section: GoalSection

    init(section: GoalSection) {
        self.section = section
    }

    var body: some View {
        HStack(spacing: 8) {
            ZStack {
                Circle()
                    .fill(section.dot.color.opacity(MaxTheme.Spacing.sectionDotOpacity))
                    .frame(
                        width: MaxTheme.Spacing.sectionDotContainer,
                        height: MaxTheme.Spacing.sectionDotContainer
                    )
                Circle()
                    .fill(section.dot.color)
                    .frame(
                        width: MaxTheme.Spacing.sectionDotSize,
                        height: MaxTheme.Spacing.sectionDotSize
                    )
            }
            MaxTheme.text(section.title, style: .sectionHeader)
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
                MaxTheme.text(goal.title, style: .rowTitle)
                MaxTheme.text(subtitle, style: .rowSubtitle)
            }
            Spacer(minLength: 8)
            Menu {
                Button("Edit", action: onEdit)
                Button("Delete", role: .destructive, action: onDelete)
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
            .accessibilityLabel("Options for \(goal.title)")
        }
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
        .accessibilityElement(children: .contain)
    }

    /// The progress note, or the category when the agent left no note yet.
    private var subtitle: String {
        goal.progressNote.isEmpty ? goal.category : goal.progressNote
    }

    private var toggleLabel: String {
        goal.status == .done ? "Mark \(goal.title) as not done" : "Mark \(goal.title) as done"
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

/// The goal categories from `docs/design.md`, for the create and edit sheets.
private enum GoalCategory: String, CaseIterable, Identifiable {
    case health = "Health"
    case people = "People"
    case money = "Money"
    case work = "Work"
    case creative = "Creative"
    case learning = "Learning"
    case habits = "Habits"

    var id: String { rawValue }

    var icon: MaxIcon {
        switch self {
        case .health: return .heart
        case .people: return .users
        case .money: return .dollarSign
        case .work: return .building
        case .creative: return .palette
        case .learning: return .laptop
        case .habits: return .circleDot
        }
    }
}

/// The small sheet for creating a goal: title, category and the tracking toggle.
private struct CreateGoalSheet: View {
    let session: GoalsSession

    var body: some View {
        GoalEditorSheet(
            session: session,
            heading: "Create a goal",
            saveTitle: "Create goal",
            title: "",
            category: GoalCategory.health.rawValue,
            tracking: true
        ) { title, category, tracking in
            await session.create(title: title, category: category, tracking: tracking)
        }
    }
}

/// The small sheet for editing a goal: title, category and the tracking toggle.
private struct EditGoalSheet: View {
    let session: GoalsSession
    let goal: Goal

    var body: some View {
        GoalEditorSheet(
            session: session,
            heading: "Edit goal",
            saveTitle: "Save",
            title: goal.title,
            category: goal.category,
            tracking: goal.status == .tracking
        ) { title, category, tracking in
            await session.edit(goal, title: title, category: category, tracking: tracking)
        }
    }
}

/// The shared goal form. Saving returns true when the sheet can close.
private struct GoalEditorSheet: View {
    let session: GoalsSession
    let heading: String
    let saveTitle: String
    let onSave: (String, String, Bool) async -> Bool

    @Environment(\.dismiss) private var dismiss
    @State private var title: String
    @State private var category: String
    @State private var tracking: Bool

    init(
        session: GoalsSession,
        heading: String,
        saveTitle: String,
        title: String,
        category: String,
        tracking: Bool,
        onSave: @escaping (String, String, Bool) async -> Bool
    ) {
        self.session = session
        self.heading = heading
        self.saveTitle = saveTitle
        self.onSave = onSave
        _title = State(initialValue: title)
        _category = State(initialValue: category)
        _tracking = State(initialValue: tracking)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            MaxTheme.text(heading, style: .sheetTitle)
                .frame(maxWidth: .infinity, alignment: .center)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text("Title", style: .caption)
                TextField("Goal title", text: $title)
            }
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text("Category", style: .caption)
                Picker("Category", selection: $category) {
                    ForEach(categoryOptions, id: \.self) { item in
                        Label {
                            Text(item)
                        } icon: {
                            (GoalCategory(rawValue: item)?.icon ?? .circleDot).image
                                .renderingMode(.template)
                                .resizable()
                                .scaledToFit()
                                .frame(width: 16, height: 16)
                        }
                        .tag(item)
                    }
                }
                .pickerStyle(.menu)
                .labelsHidden()
            }
            Toggle("Track this goal", isOn: $tracking)
            if let failure = session.failure {
                MaxTheme.text(failure, style: .caption, color: .destructive)
                    .textSelection(.enabled)
            }
            HStack(spacing: 12) {
                Button("Cancel") { dismiss() }
                    .buttonStyle(.bordered)
                    .frame(maxWidth: .infinity)
                Button(saveTitle) {
                    Task {
                        let saved = await onSave(
                            title.trimmingCharacters(in: .whitespacesAndNewlines),
                            category,
                            tracking
                        )
                        if saved { dismiss() }
                    }
                }
                .buttonStyle(.borderedProminent)
                .frame(maxWidth: .infinity)
                .disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    /// The design's categories, plus the goal's own when the agent used another one.
    private var categoryOptions: [String] {
        var options = GoalCategory.allCases.map(\.rawValue)
        if !options.contains(category) {
            options.append(category)
        }
        return options
    }
}
