import SwiftUI

/// The composer owns the draft and submit. This lane only filters the
/// authenticated catalog and lets the owner put an inspected choice in it.
struct SkillComposerLane: View {
    let session: ChatSession
    @State private var review: Review?

    private var draft: SkillSlashDraft { SkillSlashDraft(session.draft) }

    private var pickerPrefix: String? {
        guard session.canUseSkillComposer, !session.draftIsDictated else { return nil }
        return draft.pickerPrefix ?? (session.skillIssue != nil ? draft.slug : nil)
    }

    private var offersLiteral: Bool {
        draft.isSlashLeading && draft.pickerPrefix != "" && session.supportsSkills
            && session.isConnected && !session.isReadOnly && !session.isLoading
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let prefix = pickerPrefix, let catalog = session.skillCatalog {
                picker(skillPickerMatches(catalog, prefix: prefix), scope: session.skillScope)
            }
            if draft.isSlashLeading, let issue = session.skillIssue {
                ChatNotice(icon: .alert, iconColor: .textSecondary, text: issue.ownerText, alignment: .leading)
            }
            if offersLiteral {
                Button {
                    let captured = session.draft
                    let scope = session.skillScope
                    Task {
                        guard session.draft == captured, session.skillScope == scope else { return }
                        await session.sendSlashAsText(
                            language: currentDictationLocaleIdentifier(defaults: .standard, bundle: .main)
                        )
                    }
                } label: {
                    MaxTheme.text(localized("Send as text", table: "Chat"), style: .caption)
                        .frame(minHeight: MaxTheme.Spacing.minTouchTarget, alignment: .leading)
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .accessibilityIdentifier("chat-skill-send-as-text")
            }
        }
        .task(id: CatalogGate(scope: session.skillScope, active: session.canUseSkillComposer && draft.isSlashLeading)) {
            session.requestSkillCatalog()
        }
        .onChange(of: session.skillScope) { review = nil }
        .sheet(item: $review) { review in skillReview(review) }
    }

    @ViewBuilder
    private func picker(_ matches: [SkillSummary], scope: UUID) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text(localized("Skills", table: "Shared"), style: .caption)
                .accessibilityAddTraits(.isHeader)
            if matches.isEmpty {
                MaxTheme.text(
                    session.skillCatalog?.isEmpty == true
                        ? localized("No saved skills", table: "Shared") : localized("Skill is no longer available.", table: "Chat"),
                    style: .caption
                )
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(matches) { item in
                            Button {
                                if session.skillReviewSlug == item.slug {
                                    review = Review(summary: item, scope: scope)
                                } else {
                                    session.chooseSkill(item, in: scope)
                                }
                            } label: {
                                VStack(alignment: .leading, spacing: 2) {
                                    MaxTheme.verbatim("/" + item.slug, style: .body)
                                    if let title = item.title { MaxTheme.verbatim(title, style: .caption) }
                                }
                                .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget, alignment: .leading)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .maxPointerCursor()
                            .accessibilityIdentifier("chat-skill-option-\(item.slug)")
                        }
                    }
                }
                .frame(maxHeight: 128)
            }
        }
        .padding(12)
        .background(MaxTheme.ColorToken.surface.color, in: RoundedRectangle(cornerRadius: 16))
        .accessibilityIdentifier("chat-skill-picker")
    }

    private func skillReview(_ review: Review) -> some View {
        SkillRevisionReview(session: session, summary: review.summary, scope: review.scope) {
            if review.scope == session.skillScope { self.review = nil }
        }
    }

    private struct CatalogGate: Hashable {
        let scope: UUID
        let active: Bool
    }

    private struct Review: Identifiable {
        let summary: SkillSummary
        let scope: UUID
        var id: String { summary.id }
    }
}

private struct SkillRevisionReview: View {
    let session: ChatSession
    let summary: SkillSummary
    let scope: UUID
    let close: () -> Void
    @State private var instructions: String?
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.text(localized("Skill changed. Review it before sending.", table: "Chat"), style: .rowSubtitle)
            MaxTheme.verbatim("/" + summary.slug, style: .body)
            if let title = summary.title { MaxTheme.verbatim(title, style: .body) }
            if let instructions {
                ScrollView { MaxTheme.verbatim(instructions, style: .body).textSelection(.enabled) }
                Button {
                    session.chooseSkill(summary, in: scope)
                    close()
                } label: {
                    Text(localized("Use this revision", table: "Chat"))
                }
                .maxPointerCursor()
                .accessibilityIdentifier("chat-skill-use-revision")
            } else if failed {
                MaxTheme.text(localized("Skill is no longer available.", table: "Chat"), style: .caption)
            } else {
                ProgressView()
            }
            Button(action: close) { Text(localized("Cancel", table: "Shared")) }
                .maxPointerCursor()
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(minWidth: 280, idealWidth: 400, maxHeight: 420)
        .task {
            guard scope == session.skillScope, session.canUseSkillComposer else { return }
            let details = try? await session.client.skill(id: summary.id)
            guard !Task.isCancelled, scope == session.skillScope, session.canUseSkillComposer else { return }
            guard let details, details.id == summary.id, details.revision == summary.revision,
                  details.slug == summary.slug, let text = details.instructions
            else {
                failed = true
                session.invalidateSkillCatalog()
                return
            }
            instructions = text
        }
    }
}
