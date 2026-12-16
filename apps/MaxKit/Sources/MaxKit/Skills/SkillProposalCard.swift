import SwiftUI

/// A proposal reference is not approval data. Only the dedicated device read can populate
/// the review, and its displayed snapshot supplies both fields used to bind a decision.
public struct SkillProposalCard: View {
    private let proposalID: String
    private let load: @MainActor (String) async throws -> SkillProposal
    private let decide: @MainActor (String, String, SkillProposalDecision) async throws -> SkillProposal
    @State private var showingReview = false
    @State private var outcome: String?

    public init(
        proposalID: String,
        load: @escaping @MainActor (String) async throws -> SkillProposal,
        decide: @escaping @MainActor (String, String, SkillProposalDecision) async throws -> SkillProposal
    ) {
        self.proposalID = proposalID
        self.load = load
        self.decide = decide
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if outcome == "approved" {
                Text(localized("Skill saved", table: "Skills"))
            } else if outcome == "declined" {
                Text(localized("Skill declined", table: "Skills"))
            } else {
                Text(localized("Save skill?", table: "Skills"))
                    .font(.headline)
                Button { showingReview = true } label: { Text(localized("Review skill", table: "Skills")) }
                    .buttonStyle(MaxSecondaryCapsuleStyle())
                    .accessibilityIdentifier("skill-proposal-review")
            }
        }
        .padding(16)
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: RoundedRectangle(cornerRadius: 22))
        .sheet(isPresented: $showingReview) {
            SkillProposalReview(proposalID: proposalID, load: load, decide: decide) { outcome = $0 }
        }
    }
}

private struct SkillProposalReview: View {
    let proposalID: String
    let load: @MainActor (String) async throws -> SkillProposal
    let decide: @MainActor (String, String, SkillProposalDecision) async throws -> SkillProposal
    let resolved: @MainActor (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var proposal: SkillProposal?
    @State private var loadFailed = false
    @State private var decisionFailed = false
    @State private var busy = false
    @State private var loadAttempt = 0

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) { content }
                    .padding(16)
                    .frame(maxWidth: 620)
                    .frame(maxWidth: .infinity, alignment: .center)
            }
            .navigationTitle(Text(localized("Save skill?", table: "Skills")))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Text(localized("Close", table: "Shared")) }
                        .maxPointerCursor()
                        .disabled(busy)
                }
            }
        }
        .modifier(SkillSheetSize())
        .interactiveDismissDisabled(busy)
        .task(id: loadAttempt) { await reload() }
    }

    @ViewBuilder private var content: some View {
        if let proposal {
            if proposal.status == "pending", !proposal.digest.isEmpty,
               let slug = proposal.slug, let title = proposal.title, let instructions = proposal.instructions
            {
                SkillExactText(slug: slug, title: title, instructions: instructions)
                if decisionFailed {
                    SkillInlineNotice(resource: localized("Couldn’t record your decision.", table: "Skills"), id: "skill-decision-error")
                }
                // Deliberately after all content, not a toolbar/default action. The card has no Save.
                decisionButtons(proposal)
            } else if proposal.status == "approved" {
                Text(localized("Skill saved", table: "Skills"))
            } else if proposal.status == "declined" {
                Text(localized("Skill declined", table: "Skills"))
            } else {
                Text(localized("This proposal is no longer available.", table: "Skills"))
            }
        } else if loadFailed {
            SkillInlineNotice(resource: localized("Couldn’t load the skill proposal.", table: "Skills"), id: "skill-proposal-load-error")
            Button { loadAttempt += 1 } label: { Text(localized("Try again", table: "Shared")) }
                .buttonStyle(MaxSecondaryCapsuleStyle())
        } else {
            ProgressView()
        }
    }

    private func decisionButtons(_ proposal: SkillProposal) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { decisionActions(proposal) }
            VStack(alignment: .leading, spacing: 8) { decisionActions(proposal) }
        }
        .disabled(busy)
    }

    @ViewBuilder private func decisionActions(_ proposal: SkillProposal) -> some View {
        Button { submit(.decline, snapshot: proposal) } label: { Text(localized("Decline", table: "Skills")) }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .accessibilityIdentifier("skill-proposal-decline")
        Button { submit(.approve, snapshot: proposal) } label: { Text(localized("Save skill", table: "Skills")) }
            .buttonStyle(MaxPrimaryCapsuleStyle())
            .accessibilityIdentifier("skill-proposal-save")
    }

    private func reload() async {
        loadFailed = false
        do {
            let loaded = try await load(proposalID)
            try Task.checkCancellation()
            guard loaded.id == proposalID else { loadFailed = true; return }
            proposal = loaded
            if loaded.status == "approved" || loaded.status == "declined" { resolved(loaded.status) }
        } catch {
            if !Task.isCancelled { loadFailed = true }
        }
    }

    private func submit(_ decision: SkillProposalDecision, snapshot: SkillProposal) {
        guard !busy else { return }
        busy = true
        decisionFailed = false
        Task { @MainActor in
            defer { busy = false }
            do {
                let result = try await decide(snapshot.id, snapshot.digest, decision)
                let expected = decision == .approve ? "approved" : "declined"
                guard result.id == snapshot.id, result.status == expected else {
                    decisionFailed = true
                    return
                }
                resolved(result.status)
                dismiss()
            } catch {
                decisionFailed = true
            }
        }
    }
}

/// Never use the chat Markdown renderer here: links, whitespace and punctuation are review data.
struct SkillExactText: View {
    let slug: String
    let title: String
    let instructions: String

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(title, style: .rowTitle)
                    .accessibilityIdentifier("skill-exact-title")
                MaxTheme.verbatim("/\(slug)", style: .caption)
                    .accessibilityIdentifier("skill-exact-slug")
            }
            MaxTheme.verbatim(instructions, style: .body)
                .accessibilityIdentifier("skill-exact-instructions")
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }
}

struct SkillInlineNotice: View {
    let resource: LocalizedStringResource
    let id: String

    var body: some View {
        MaxTheme.text(resource, style: .caption, color: .textPrimary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(id)
    }
}

struct SkillSheetSize: ViewModifier {
    func body(content: Content) -> some View {
        #if os(macOS)
        content.frame(minWidth: 450, idealWidth: 540, minHeight: 420, idealHeight: 560)
        #else
        content
        #endif
    }
}
