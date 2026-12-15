import SwiftUI

/// Shared Mac and iPhone settings page. The summaries only navigate; every mutation
/// starts from a full device read of the selected skill and its exact revision.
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
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if failed { loadError }
                if let skills {
                    if skills.isEmpty, !failed { Text(localized("No saved skills", table: "Shared")) }
                    if !skills.isEmpty { catalog(skills) }
                } else if !failed {
                    ProgressView()
                }
            }
            .padding(16)
            .frame(maxWidth: 620)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .navigationTitle(Text(localized("Skills", table: "Shared")))
        .accessibilityIdentifier("skills-settings")
        .task(id: attempt) { await reload() }
        .refreshable { attempt += 1 }
        .sheet(item: $selection) { selected in
            SkillDetailSheet(id: selected.id, load: detail, edit: edit, delete: delete) {
                attempt += 1
            }
        }
    }

    private var loadError: some View {
        VStack(alignment: .leading, spacing: 8) {
            SkillInlineNotice(resource: localized("Couldn’t load skills.", table: "Skills"), id: "skills-load-error")
            Button { attempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                .buttonStyle(MaxSecondaryCapsuleStyle())
        }
    }

    private func catalog(_ skills: [SkillSummary]) -> some View {
        SettingsCard {
            ForEach(skills, id: \.id) { skill in
                if skill.id != skills.first?.id { SettingsDivider() }
                Button { selection = Selection(id: skill.id) } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            if let title = skill.title { Text(verbatim: title).font(.headline) }
                            Text(verbatim: "/\(skill.slug)").font(.subheadline.monospaced())
                        }
                        Spacer(minLength: 8)
                        SettingsChevron()
                    }
                    .settingsRowFrame()
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("skills-row-\(skill.slug)")
            }
        }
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
            ScrollView {
                VStack(alignment: .leading, spacing: 16) { content }
                    .padding(16)
                    .frame(maxWidth: 620)
                    .frame(maxWidth: .infinity, alignment: .center)
            }
            .navigationTitle(Text(localized("Skills", table: "Shared")))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Text(localized("Close", table: "Shared")) }
                        .disabled(deleting)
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

    @ViewBuilder private var content: some View {
        if let revision, let snapshot = EditableSkillSnapshot(revision) {
            SkillExactText(slug: revision.slug, title: snapshot.title, instructions: snapshot.instructions)
            if let deleteError {
                SkillInlineNotice(resource: deleteMessage(deleteError), id: "skill-delete-error")
                if deleteError == .changed {
                    Button { attempt += 1 } label: { Text(localized("Review current version", table: "Skills")) }
                        .buttonStyle(MaxSecondaryCapsuleStyle())
                }
            }
            actions
        } else if missing {
            Text(localized("This skill is no longer available.", table: "Skills"))
        } else if failed {
            SkillInlineNotice(resource: localized("Couldn’t load the skill.", table: "Skills"), id: "skill-detail-load-error")
            Button { attempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                .buttonStyle(MaxSecondaryCapsuleStyle())
        } else {
            ProgressView()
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
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .accessibilityIdentifier("skill-edit")
        Button(role: .destructive) {
            guard let revision else { return }
            pendingDeletion = revision
            confirmingDelete = true
        } label: { Text(localized("Delete", table: "Shared")) }
            .buttonStyle(MaxSecondaryCapsuleStyle())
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
