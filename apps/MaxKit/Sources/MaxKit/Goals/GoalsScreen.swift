import SwiftUI

/// The Goals screen: the "Tracking" and "Goals" sections from maxd, the
/// checkbox rows, the collapsed "Completed" section, and "Create a goal" with
/// its category rows, each section closed by a divider. See `docs/design.md`,
/// "Screens and components → Goals".
public struct GoalsScreen: View {
    /// Whether the screen names itself. The Mac page frame names it and
    /// gives it the wider page column, so the framed screen starts at
    /// its sections (`docs/mac-design.md` step 5).
    private enum Title {
        case shown
        case framed
    }

    @Bindable private var session: GoalsSession
    private let title: Title
    private let onCompose: (String) -> Void
    @State private var creatingGoal: GoalCreation?
    @State private var editingGoal: Goal?
    @State private var deletingGoal: Goal?
    @State private var showCompleted = false

    public init(session: GoalsSession, onCompose: @escaping (String) -> Void) {
        self.session = session
        self.title = .shown
        self.onCompose = onCompose
    }

    /// The screen without its title, for the Mac page frame, which
    /// supplies the large title and the ellipsis actions.
    public init(framedSession session: GoalsSession, onCompose: @escaping (String) -> Void) {
        self.session = session
        self.title = .framed
        self.onCompose = onCompose
    }

    public var body: some View {
        MaxScreenScroll(
            refresh: { await session.load() },
            columnWidth: title == .framed
                ? MaxTheme.Spacing.pageColumnWidth
                : MaxReadableColumn.width
        ) {
            if title == .shown {
                MaxScreenHeader(title: localized("Goals"))
            }
            if let failure = session.inlineFailure {
                MaxInlineError(message: failure, action: retry)
            }
            content
        }
        .task { await session.loadIfStale(now: .now) }
        .sheet(item: $creatingGoal) { creation in
            CreateGoalSheet(session: session, creation: creation)
        }
        .sheet(item: $editingGoal) { goal in
            EditGoalSheet(session: session, goal: goal)
        }
        .confirmationDialog(
            Text(localized("Delete this goal?")),
            isPresented: deleteConfirmationPresented,
            titleVisibility: .visible,
            presenting: deletingGoal
        ) { goal in
            Button(role: .destructive) {
                Task { await session.delete(goal) }
            } label: {
                Text("Delete", bundle: .module)
            }
            .accessibilityIdentifier("goal-delete-confirm")
            Button(role: .cancel) {} label: { Text("Cancel", bundle: .module) }
        } message: { goal in
            Text(localized("\(goal.title) will be deleted."))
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
        // The goals first: with goals on screen a refresh's `isLoading` is
        // never read, so it cannot redraw the rows twice.
        if session.goals.isEmpty && session.isLoading {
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
                RowDivider()
            }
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
        switch section.kind {
        case .done:
            completedSection(section)
        case .tracking, .goals:
            VStack(alignment: .leading, spacing: 4) {
                GoalSectionHeader(section: section)
                if section.goals.isEmpty {
                    MaxTheme.text(
                        localized("You aren’t tracking any goals yet."), style: .rowSubtitle
                    )
                } else {
                    goalRows(section)
                }
            }
        }
    }

    /// The completed goals behind a header that shows their count and opens
    /// and closes the list, with a chevron that turns as it opens.
    private func completedSection(_ section: GoalSection) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Button {
                withAnimation(.snappy) { showCompleted.toggle() }
            } label: {
                HStack(spacing: 8) {
                    MaxTheme.verbatim(
                        "\(section.title) · \(section.goals.count)", style: .rowTitle
                    )
                    Spacer(minLength: 8)
                    MaxIcon.disclosure.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .rotationEffect(.degrees(showCompleted ? 90 : 0))
                        .accessibilityHidden(true)
                }
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(
                showCompleted ? Text(localized("Expanded")) : Text(localized("Collapsed"))
            )
            .accessibilityIdentifier("goals-completed-toggle")
            if showCompleted {
                goalRows(section)
                    .transition(.opacity)
            }
        }
    }

    private func goalRows(_ section: GoalSection) -> some View {
        LazyVStack(spacing: 0) {
            ForEach(section.goals) { goal in
                GoalRow(
                    goal: goal,
                    depth: section.depths[goal.id] ?? 0,
                    isChanging: session.isChanging(goal),
                    onToggle: { Task { await session.toggle(goal) } },
                    onDiscuss: { onCompose(goalDiscussionDraft(goal)) },
                    onAddSubgoal: addSubgoalAction(goal),
                    onDetach: detachAction(goal),
                    onEdit: { editingGoal = goal },
                    onDelete: { deletingGoal = goal }
                )
            }
        }
    }

    private func addSubgoalAction(_ goal: Goal) -> (() -> Void)? {
        guard session.supportsHierarchy else { return nil }
        return { creatingGoal = GoalCreation(category: goal.category, parent: goal) }
    }

    private func detachAction(_ goal: Goal) -> (() -> Void)? {
        guard session.supportsHierarchy, goal.parentID != nil else { return nil }
        return { Task { await session.detach(goal) } }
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
                    GoalCategoryRow(category: category) {
                        creatingGoal = GoalCreation(category: category.rawValue)
                    }
                }
            }
        }
    }
}
