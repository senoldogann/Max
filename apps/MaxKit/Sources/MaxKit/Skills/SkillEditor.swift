import SwiftUI

struct EditableSkillSnapshot: Equatable {
    let id: String
    let slug: String
    let revision: Int
    let title: String
    let instructions: String

    init(id: String, slug: String, revision: Int, title: String, instructions: String) {
        self.id = id
        self.slug = slug
        self.revision = revision
        self.title = title
        self.instructions = instructions
    }

    init?(_ detail: SkillDetails) {
        guard let title = detail.title, let instructions = detail.instructions else { return nil }
        self.init(id: detail.id, slug: detail.slug, revision: detail.revision, title: title, instructions: instructions)
    }
}

/// A conflict freezes the expected revision but does not touch either text field.
/// Loading a newer version is not consent to overwrite it.
struct SkillEditDraft {
    private(set) var source: EditableSkillSnapshot
    private(set) var needsReview = false
    private(set) var current: EditableSkillSnapshot?
    var title: String
    var instructions: String

    init(source: EditableSkillSnapshot) {
        self.source = source
        title = source.title
        instructions = source.instructions
    }

    var expectedRevision: Int? { needsReview ? nil : source.revision }

    mutating func markChanged() {
        needsReview = true
        current = nil
    }

    mutating func showCurrent(_ candidate: EditableSkillSnapshot) -> Bool {
        guard needsReview, candidate.id == source.id, candidate.slug == source.slug,
              candidate.revision > source.revision else { return false }
        current = candidate
        return true
    }

    mutating func useReviewedRevision() {
        guard let current, needsReview else { return }
        source = current
        self.current = nil
        needsReview = false
    }
}

struct SkillEditor: View {
    private let load: @MainActor (String) async throws -> SkillDetails
    private let edit: @MainActor (String, Int, String, String) async throws -> SkillDetails
    private let didSave: @MainActor (SkillDetails) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var draft: SkillEditDraft
    @State private var busy = false
    @State private var unavailable = false
    @State private var notice: LocalizedStringResource?

    init(
        snapshot: EditableSkillSnapshot,
        load: @escaping @MainActor (String) async throws -> SkillDetails,
        edit: @escaping @MainActor (String, Int, String, String) async throws -> SkillDetails,
        didSave: @escaping @MainActor (SkillDetails) -> Void
    ) {
        self.load = load
        self.edit = edit
        self.didSave = didSave
        _draft = State(initialValue: SkillEditDraft(source: snapshot))
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    fields
                    if let notice { SkillInlineNotice(resource: notice, id: "skill-edit-error") }
                    if draft.needsReview { conflictReview }
                    if !draft.needsReview && !unavailable { saveReview }
                }
                .padding(16)
                .frame(maxWidth: 620)
                .frame(maxWidth: .infinity, alignment: .center)
            }
            .navigationTitle(Text(localized("Edit skill", table: "Skills")))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Text(localized("Cancel", table: "Shared")) }
                        .maxPointerCursor()
                        .disabled(busy)
                }
            }
        }
        .modifier(SkillSheetSize())
        .interactiveDismissDisabled(busy || draft.title != draft.source.title || draft.instructions != draft.source.instructions)
    }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.verbatim("/\(draft.source.slug)", style: .caption)
            MaxTheme.text(localized("Skill title", table: "Skills"), style: .rowTitle)
            TextField(text: $draft.title) { Text(localized("Skill title", table: "Skills")) }
                .textFieldStyle(.roundedBorder)
                .accessibilityIdentifier("skill-edit-title")
            MaxTheme.text(localized("Skill instructions", table: "Skills"), style: .rowTitle)
            TextEditor(text: $draft.instructions)
                .frame(minHeight: 140)
                .overlay {
                    RoundedRectangle(cornerRadius: 8)
                        .strokeBorder(MaxTheme.ColorToken.controlStroke.color)
                        .allowsHitTesting(false)
                }
                .accessibilityLabel(Text(localized("Skill instructions", table: "Skills")))
                .accessibilityIdentifier("skill-edit-instructions")
        }
        .disabled(busy)
    }

    @ViewBuilder private var conflictReview: some View {
        if let current = draft.current {
            MaxTheme.text(localized("Current version", table: "Skills"), style: .rowTitle)
            SkillExactText(slug: current.slug, title: current.title, instructions: current.instructions)
            Button {
                draft.useReviewedRevision()
                notice = nil
            } label: {
                Text(localized("Use current revision", table: "Skills"))
            }
            .buttonStyle(SkillCapsuleStyle())
            .accessibilityIdentifier("skill-edit-rebase")
        } else if !unavailable {
            Button { loadCurrent() } label: { Text(localized("Review current version", table: "Skills")) }
                .buttonStyle(SkillCapsuleStyle())
                .disabled(busy)
                .accessibilityIdentifier("skill-edit-review-current")
        }
    }

    private var saveReview: some View {
        VStack(alignment: .leading, spacing: 12) {
            Divider()
            SkillExactText(slug: draft.source.slug, title: draft.title, instructions: draft.instructions)
            Button { save() } label: { Text(localized("Save changes", table: "Skills")) }
                .buttonStyle(SkillCapsuleStyle(filled: true))
                .disabled(busy || draft.title.isEmpty || draft.instructions.isEmpty)
                .accessibilityIdentifier("skill-edit-save")
        }
    }

    private func loadCurrent() {
        guard !busy else { return }
        busy = true
        Task { @MainActor in
            defer { busy = false }
            do {
                let latest = try await load(draft.source.id)
                guard let snapshot = EditableSkillSnapshot(latest), draft.showCurrent(snapshot) else {
                    notice = localized("Couldn’t load the skill.", table: "Skills")
                    return
                }
                notice = localized("Skill changed. Your draft is still here.", table: "Skills")
            } catch {
                if SkillFailure.reason(for: error) == .unavailable {
                    unavailable = true
                    notice = localized("This skill is no longer available.", table: "Skills")
                } else {
                    notice = localized("Couldn’t load the skill.", table: "Skills")
                }
            }
        }
    }

    private func save() {
        guard let expectedRevision = draft.expectedRevision, !busy, !unavailable else { return }
        let id = draft.source.id
        let title = draft.title
        let instructions = draft.instructions
        busy = true
        notice = nil
        Task { @MainActor in
            defer { busy = false }
            do {
                let result = try await edit(id, expectedRevision, title, instructions)
                guard let saved = EditableSkillSnapshot(result), saved.id == id,
                      saved.slug == draft.source.slug, saved.revision > expectedRevision else {
                    notice = localized("Couldn’t save changes.", table: "Skills")
                    return
                }
                didSave(result)
                dismiss()
            } catch {
                switch SkillFailure.reason(for: error) {
                case .changed:
                    draft.markChanged()
                    notice = localized("Skill changed. Your draft is still here.", table: "Skills")
                case .unavailable:
                    unavailable = true
                    notice = localized("This skill is no longer available.", table: "Skills")
                default:
                    notice = localized("Couldn’t save changes.", table: "Skills")
                }
            }
        }
    }
}
