import SwiftUI

/// Shared Mac and iPhone settings page. The summaries only navigate; every mutation
/// starts from a full device read of the selected skill and its exact revision.
///
/// The phone stacks one grouped card; the Mac uses the grouped form every
/// other pane of its Settings window is built from (task 663). Neither host
/// needs a title from here: both already name the pane.
public struct SkillsSettingsView: View {
    private let load: @MainActor () async throws -> [SkillSummary]
    private let detail: @MainActor (String) async throws -> SkillDetails
    private let edit: @MainActor (String, Int, String, String) async throws -> SkillDetails
    private let delete: @MainActor (String, Int) async throws -> Void

    @State private var skills: [SkillSummary]?
    @State private var selection: Selection?
    @State private var failed = false
    @State private var attempt = 0

    public init(
        load: @escaping @MainActor () async throws -> [SkillSummary],
        detail: @escaping @MainActor (String) async throws -> SkillDetails,
        edit: @escaping @MainActor (String, Int, String, String) async throws -> SkillDetails,
        delete: @escaping @MainActor (String, Int) async throws -> Void
    ) {
        self.load = load
        self.detail = detail
        self.edit = edit
        self.delete = delete
    }

    private struct Selection: Identifiable {
        let id: String
    }

    public var body: some View {
        layout
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("skills-settings")
            .task(id: attempt) { await reload() }
            .sheet(item: $selection) { selected in
                SkillDetailSheet(id: selected.id, load: detail, edit: edit, delete: delete) {
                    attempt += 1
                }
            }
    }

    @ViewBuilder
    private var layout: some View {
        if let skills, !skills.isEmpty {
            catalog(skills)
        } else if failed {
            statePage { loadError.padding(.top, MaxStateMetrics.topInset) }
        } else if skills != nil {
            statePage { emptyState }
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// A state with no catalog under it.
    private func statePage<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        ScrollView {
            content()
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
    }

    private var emptyState: some View {
        MaxStateView(
            icon: .listChecks, title: localized("No saved skills", table: "Shared"),
            message: localized("Skills you save will show up here.", table: "Skills"),
            action: nil
        )
        .accessibilityIdentifier("skills-empty")
    }

    private var loadError: some View {
        VStack(alignment: .leading, spacing: 8) {
            SkillInlineNotice(resource: localized("Couldn’t load skills.", table: "Skills"), id: "skills-load-error")
            Button { attempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                .buttonStyle(SkillCapsuleStyle())
                .accessibilityIdentifier("skills-load-retry")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    // MARK: - Catalog

    @ViewBuilder
    private func catalog(_ skills: [SkillSummary]) -> some View {
        #if os(macOS)
        Form {
            if failed {
                Section { loadErrorRow }
            }
            Section {
                ForEach(skills, id: \.id) { skill in
                    row(skill)
                }
            }
        }
        .formStyle(.grouped)
        #else
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if failed { loadError }
                SettingsCard {
                    ForEach(skills, id: \.id) { skill in
                        if skill.id != skills.first?.id { SettingsDivider() }
                        row(skill)
                    }
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        #endif
    }

    /// The load error as a form row, without the state page's top inset.
    private var loadErrorRow: some View {
        HStack(spacing: 12) {
            SkillInlineNotice(resource: localized("Couldn’t load skills.", table: "Skills"), id: "skills-load-error")
            Spacer(minLength: 8)
            Button { attempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                .buttonStyle(SkillCapsuleStyle())
                .accessibilityIdentifier("skills-load-retry")
        }
    }

    private func row(_ skill: SkillSummary) -> some View {
        Button { selection = Selection(id: skill.id) } label: {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                VStack(alignment: .leading, spacing: 2) {
                    if let title = skill.title {
                        MaxTheme.verbatim(title, style: .body)
                        MaxTheme.verbatim("/\(skill.slug)", style: .caption)
                    } else {
                        MaxTheme.verbatim("/\(skill.slug)", style: .body)
                    }
                }
                Spacer(minLength: 8)
                SettingsChevron()
            }
            #if os(iOS)
            .settingsRowFrame()
            #endif
            .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .accessibilityIdentifier("skills-row-\(skill.slug)")
    }

    private func reload() async {
        failed = false
        do {
            let loaded = try await load()
            try Task.checkCancellation()
            skills = loaded
        } catch {
            if !Task.isCancelled { failed = true }
        }
    }
}

/// The capsule the skills pane's own actions use: 28 pt on the Mac, the
/// 44 pt touch capsule on the phone. `MaxSecondaryCapsuleStyle` is 44 pt on
/// both, and the Mac's 28 pt styles live in the Mac app target.
struct SkillCapsuleStyle: ButtonStyle {
    /// The one main action of the sheet, in the chat theme's accent.
    var filled = false

    func makeBody(configuration: Configuration) -> some View {
        SkillCapsuleLabel(
            label: configuration.label, isPressed: configuration.isPressed, filled: filled
        )
    }
}

private struct SkillCapsuleLabel: View {
    let label: ButtonStyleConfiguration.Label
    let isPressed: Bool
    let filled: Bool
    @Environment(\.isEnabled) private var isEnabled
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    private var ink: Color {
        filled ? Color(pair: appearance.tokens.onAccent) : MaxTheme.ColorToken.textPrimary.color
    }

    private var fill: Color {
        filled ? Color(pair: appearance.tokens.accent) : MaxTheme.ColorToken.surfaceMuted.color
    }

    var body: some View {
        label
            #if os(macOS)
            .font(MaxTheme.TextStyle.body.font.weight(.medium))
            .padding(.horizontal, 14)
            .frame(height: 28)
            #else
            .font(MaxTheme.TextStyle.namePill.font)
            .padding(.horizontal, 20)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            #endif
            .foregroundStyle(ink)
            .tint(ink)
            .lineLimit(1)
            .background(fill, in: Capsule())
            .contentShape(Capsule()).maxPointerCursor()
            .opacity(isEnabled ? (isPressed ? 0.7 : 1) : 0.5)
    }
}

private struct SkillDetailSheet: View {
    let id: String
    let load: @MainActor (String) async throws -> SkillDetails
    let edit: @MainActor (String, Int, String, String) async throws -> SkillDetails
    let delete: @MainActor (String, Int) async throws -> Void
    let onMutation: @MainActor () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var revision: SkillDetails?
    @State private var attempt = 0
    @State private var failed = false
    @State private var missing = false
    @State private var showingEditor = false
    @State private var confirmingDelete = false
    @State private var pendingDeletion: SkillDetails?
    @State private var deleting = false
    @State private var deleteError: SkillFailure?

    var body: some View {
        NavigationStack {
            layout
                .navigationTitle(detailTitle)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button { dismiss() } label: { Text(localized("Close", table: "Shared")) }
                            .maxPointerCursor().disabled(deleting)
                    }
                }
        }
        .modifier(SkillSheetSize())
        .interactiveDismissDisabled(deleting)
        .task(id: attempt) { await reload() }
        .sheet(isPresented: $showingEditor) {
            if let revision, let snapshot = EditableSkillSnapshot(revision) {
                SkillEditor(snapshot: snapshot, load: load, edit: edit) { saved in
                    self.revision = saved
                    onMutation()
                }
            }
        }
        .alert(Text(localized("Delete skill?", table: "Skills")), isPresented: $confirmingDelete, presenting: pendingDeletion) { snapshot in
            Button(role: .cancel) { pendingDeletion = nil } label: { Text(localized("Cancel", table: "Shared")) }
            Button(role: .destructive) { remove(snapshot) } label: { Text(localized("Delete", table: "Shared")) }
                .accessibilityIdentifier("skill-delete-confirm")
        } message: { snapshot in
            Text(verbatim: "\(snapshot.title ?? "")\n/\(snapshot.slug)")
        }
    }

    /// The skill's own name once read; the pane's name until then.
    private var detailTitle: Text {
        if let title = revision?.title {
            return Text(verbatim: title)
        }
        return Text(localized("Skills", table: "Shared"))
    }

    @ViewBuilder
    private var layout: some View {
        #if os(macOS)
        Form {
            content
        }
        .formStyle(.grouped)
        #else
        ScrollView {
            VStack(alignment: .leading, spacing: 16) { content }
                .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        #endif
    }

    @ViewBuilder private var content: some View {
        if let revision, let snapshot = EditableSkillSnapshot(revision) {
            #if os(macOS)
            Section {
                SkillExactText(slug: revision.slug, title: snapshot.title, instructions: snapshot.instructions)
            }
            #else
            SettingsCard {
                SkillExactText(slug: revision.slug, title: snapshot.title, instructions: snapshot.instructions)
                    .padding(MaxTheme.Spacing.screenMargin)
            }
            #endif
            if let deleteError {
                deleteErrorView(deleteError)
            }
            actions
        } else if missing {
            MaxTheme.text(
                localized("This skill is no longer available.", table: "Skills"), style: .body
            )
            .accessibilityIdentifier("skill-detail-missing")
        } else if failed {
            VStack(alignment: .leading, spacing: 8) {
                SkillInlineNotice(resource: localized("Couldn’t load the skill.", table: "Skills"), id: "skill-detail-load-error")
                Button { attempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                    .buttonStyle(SkillCapsuleStyle())
                    .accessibilityIdentifier("skill-detail-retry")
            }
        } else {
            ProgressView()
        }
    }

    private func deleteErrorView(_ failure: SkillFailure) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            SkillInlineNotice(resource: deleteMessage(failure), id: "skill-delete-error")
            if failure == .changed {
                Button { attempt += 1 } label: { Text(localized("Review current version", table: "Skills")) }
                    .buttonStyle(SkillCapsuleStyle())
                    .accessibilityIdentifier("skill-review-current")
            }
        }
    }

    private var actions: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { actionButtons }
            VStack(alignment: .leading, spacing: 8) { actionButtons }
        }
        .disabled(deleting || deleteError == .changed || deleteError == .unavailable)
    }

    @ViewBuilder private var actionButtons: some View {
        Button { showingEditor = true } label: { Text(localized("Edit skill", table: "Skills")) }
            .buttonStyle(SkillCapsuleStyle())
            .accessibilityIdentifier("skill-edit")
        Button(role: .destructive) {
            guard let revision else { return }
            pendingDeletion = revision
            confirmingDelete = true
        } label: { Text(localized("Delete", table: "Shared")) }
            .buttonStyle(SkillCapsuleStyle())
            .accessibilityIdentifier("skill-delete")
    }

    private func reload() async {
        revision = nil
        failed = false
        missing = false
        deleteError = nil
        do {
            let loaded = try await load(id)
            try Task.checkCancellation()
            guard loaded.id == id, EditableSkillSnapshot(loaded) != nil else { failed = true; return }
            revision = loaded
        } catch {
            guard !Task.isCancelled else { return }
            missing = SkillFailure.reason(for: error) == .unavailable
            failed = !missing
        }
    }

    private func remove(_ snapshot: SkillDetails) {
        guard !deleting else { return }
        pendingDeletion = nil
        deleting = true
        deleteError = nil
        Task { @MainActor in
            defer { deleting = false }
            do {
                try await delete(snapshot.id, snapshot.revision)
                onMutation()
                dismiss()
            } catch {
                deleteError = SkillFailure.reason(for: error) ?? .invalid
                if deleteError == .unavailable { onMutation() }
            }
        }
    }

    private func deleteMessage(_ failure: SkillFailure) -> LocalizedStringResource {
        switch failure {
        case .changed: localized("Skill changed. Review it before deleting.", table: "Skills")
        case .unavailable: localized("This skill is no longer available.", table: "Skills")
        default: localized("Couldn’t delete the skill.", table: "Skills")
        }
    }
}
