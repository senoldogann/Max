import SwiftUI

/// The small sheet for creating a goal: title, category and the tracking toggle.
struct CreateGoalSheet: View {
    let session: GoalsSession
    let category: GoalCategory

    var body: some View {
        GoalEditorSheet(
            session: session,
            heading: "Create a goal",
            saveTitle: "Create goal",
            title: "",
            category: category.rawValue,
            tracking: true
        ) { title, category, tracking in
            await session.create(title: title, category: category, tracking: tracking)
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
