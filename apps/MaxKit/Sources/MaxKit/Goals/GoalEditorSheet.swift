import SwiftUI

struct GoalCreation: Identifiable {
    let category: String
    var parent: Goal? = nil

    var id: String { parent.map { "subgoal-\($0.id)" } ?? "goal-\(category)" }
}

/// The small sheet for creating either a top-level goal or a subgoal.
struct CreateGoalSheet: View {
    let session: GoalsSession
    let creation: GoalCreation

    var body: some View {
        GoalEditorSheet(
            session: session,
            heading: creation.parent == nil ? localized("Create a goal", table: "Shared") : localized("Add subgoal", table: "Goals"),
            saveTitle: creation.parent == nil ? localized("Create goal", table: "Goals") : localized("Add subgoal", table: "Goals"),
            title: "",
            category: creation.category,
            tracking: creation.parent?.status != .active
        ) { title, category, tracking in
            await session.create(
                title: title, category: category, tracking: tracking, parentID: creation.parent?.id
            )
        }
    }
}

/// The small sheet for editing a goal: title, category and the tracking toggle.
struct EditGoalSheet: View {
    let session: GoalsSession
    let goal: Goal

    var body: some View {
        GoalEditorSheet(
            session: session,
            heading: localized("Edit goal", table: "Goals"),
            saveTitle: localized("Save", table: "Shared"),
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
    let heading: LocalizedStringResource
    let saveTitle: LocalizedStringResource
    let onSave: (String, String, Bool) async -> Bool

    @Environment(\.dismiss) private var dismiss
    @State private var title: String
    @State private var category: String
    @State private var tracking: Bool
    @State private var isSaving = false

    init(
        session: GoalsSession,
        heading: LocalizedStringResource,
        saveTitle: LocalizedStringResource,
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
        VStack(alignment: .leading, spacing: 20) {
            MaxTheme.text(heading, style: .sheetTitle)
                .frame(maxWidth: .infinity, alignment: .center)
            TextField(localized("Goal title", table: "Goals"), text: $title)
                .accessibilityIdentifier("goal-editor-title")
                .textFieldStyle(.plain)
                .font(MaxTheme.TextStyle.body.font)
                .padding(.horizontal, 16)
                .frame(minHeight: GoalEditorMetrics.rowHeight)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: fieldShape)
            optionsCard
            if let failure = session.editorFailure {
                failureLine(failure)
            }
            buttons
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.top, 24)
        .padding(.bottom, MaxTheme.Spacing.screenMargin)
        .onAppear { session.clearEditorFailure() }
        #if os(iOS)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(MaxTheme.Radius.sheet)
        .presentationBackground(MaxTheme.ColorToken.surface.color)
        #else
        .frame(minWidth: GoalEditorMetrics.macWidth)
        #endif
    }

    private var fieldShape: RoundedRectangle {
        RoundedRectangle(cornerRadius: 16, style: .continuous)
    }

    /// The category menu and the tracking switch, in one muted card.
    private var optionsCard: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                MaxTheme.text(localized("Category", table: "Shared"), style: .body)
                Spacer(minLength: 8)
                Picker(localized("Category", table: "Shared"), selection: $category) {
                    ForEach(categoryOptions, id: \.self) { item in
                        categoryLabel(item).tag(item)
                    }
                }
                .pickerStyle(.menu)
                .maxPointerCursor()
                .labelsHidden()
                .tint(MaxTheme.ColorToken.textSecondary.color)
            }
            .padding(.horizontal, 16)
            .frame(minHeight: GoalEditorMetrics.rowHeight)
            RowDivider()
                .padding(.leading, 16)
            Toggle(isOn: $tracking) {
                MaxTheme.text(localized("Track this goal", table: "Goals"), style: .body)
            }
            .maxPointerCursor()
            .padding(.horizontal, 16)
            .frame(minHeight: GoalEditorMetrics.rowHeight)
        }
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: fieldShape)
    }

    private func categoryLabel(_ item: String) -> some View {
        Label {
            Text(GoalCategory(rawValue: item)?.label ?? item)
        } icon: {
            (GoalCategory(rawValue: item)?.icon ?? .circleDot).image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
        }
    }

    /// Why the last save failed: the alert glyph and the owner-facing sentence.
    private func failureLine(_ failure: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 16, height: 16)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(failure, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }

    /// Cancel and save as two equal capsules; save shows a spinner while it runs.
    private var buttons: some View {
        HStack(spacing: 12) {
            Button { dismiss() } label: {
                Text("Cancel", tableName: "Shared", bundle: .module)
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            Button(action: save) {
                ZStack {
                    Text(saveTitle).opacity(isSaving ? 0 : 1)
                    if isSaving {
                        ProgressView().controlSize(.small)
                    }
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(MaxPrimaryCapsuleStyle())
            .accessibilityIdentifier("goal-editor-save")
            .disabled(trimmedTitle.isEmpty || isSaving)
        }
    }

    private var trimmedTitle: String {
        title.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func save() {
        isSaving = true
        Task {
            let saved = await onSave(trimmedTitle, category, tracking)
            isSaving = false
            if saved { dismiss() }
        }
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

/// The measures of the goal sheet.
private enum GoalEditorMetrics {
    static let rowHeight: CGFloat = 52
    static let macWidth: CGFloat = 380
}
