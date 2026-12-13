import SwiftUI

/// The card Max shows in the chat before a risky action: what it wants to
/// do, where and with which account or app, and Allow and Deny while the
/// decision is the owner's.
///
/// The title is worded here from the engine's closed title kind and its
/// typed arguments; the summary and detail values are untrusted text, so
/// they are shown verbatim, never as Markdown or links. A sensitive
/// detail row renders as a mask whatever value arrived. An unknown
/// category is a neutral card with only Deny enabled: this build cannot
/// describe the action, so it never offers to allow it.
public struct ApprovalCard: View {
    private let approval: ChatApproval
    private let onDecide: (Bool) -> Void
    @State private var summaryExpanded = false
    @Environment(\.locale) private var locale

    public init(approval: ChatApproval, onDecide: @escaping (Bool) -> Void) {
        self.approval = approval
        self.onDecide = onDecide
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            details
            footer
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 12) {
            ChatCardIcon(icon: cardIcon)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(
                    approvalTitleText(
                        key: approval.titleKey,
                        args: approval.titleArgs,
                        category: approval.category,
                        locale: locale
                    ),
                    style: .rowTitle
                )
                .accessibilityIdentifier("approval-card-title")
                summary
            }
        }
    }

    /// Why Max wants this, in the engine's words: two lines, expandable
    /// on tap when the summary runs longer.
    private var summary: some View {
        Button {
            summaryExpanded.toggle()
        } label: {
            MaxTheme.verbatim(approval.summary, style: .rowSubtitle)
                .lineLimit(summaryExpanded ? nil : 2)
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint(Text(localized("Show the full summary")))
    }

    private var cardIcon: MaxIcon {
        approval.icon.map(approvalIconGlyph) ?? approvalCategoryIcon(approval.category)
    }

    /// One Category row per category the approval covers, with the
    /// engine's detail rows around them: never fewer categories than
    /// the approval actually spans.
    private var detailRows: [ApprovalDetailRow] {
        approvalCardRows(
            categories: approval.categories,
            details: approval.details,
            locale: locale
        )
    }

    /// Whether any covered category is one this build does not know:
    /// then the card is neutral and only Deny is enabled, however
    /// specific the primary category is.
    private var hasUnknownCategory: Bool {
        approval.categories.contains(where: \.isUnknown)
    }

    private var details: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(detailRows.enumerated()), id: \.offset) { _, row in
                    HStack(alignment: .firstTextBaseline, spacing: 12) {
                        MaxTheme.verbatim(row.label, style: .caption)
                            .frame(width: 96, alignment: .leading)
                        MaxTheme.verbatim(row.value, style: .caption, color: .textPrimary)
                            .textSelection(.enabled)
                        Spacer(minLength: 0)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxHeight: 180)
        .padding(12)
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: RoundedRectangle(cornerRadius: 16))
    }

    @ViewBuilder
    private var footer: some View {
        switch approval.status {
        case .pending:
            VStack(alignment: .leading, spacing: 8) {
                if hasUnknownCategory {
                    MaxTheme.text(
                        localized("Max asks about an action this app does not know yet; update this app to allow it."),
                        style: .caption, color: .textSecondary
                    )
                }
                VStack(spacing: 4) {
                    ChatCardButton(title: localized("Allow"), fill: .link, ink: nil) { onDecide(true) }
                        .disabled(approval.isDeciding || hasUnknownCategory)
                        .accessibilityIdentifier("approval-card-allow")
                    Button {
                        onDecide(false)
                    } label: {
                        MaxTheme.text(localized("Deny"), style: .body, color: .textPrimary)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(approval.isDeciding)
                    .accessibilityIdentifier("approval-card-deny")
                }
                if let error = approval.decisionError {
                    MaxTheme.verbatim(error, style: .caption, color: .destructive)
                        .textSelection(.enabled)
                }
            }
        case .allowed:
            MaxTheme.text(localized("Allowed"), style: .caption, color: .textSecondary)
        case .denied:
            MaxTheme.text(localized("Denied"), style: .caption, color: .textSecondary)
        case .expired:
            MaxTheme.text(localized("Expired"), style: .caption, color: .textSecondary)
        case .unknown:
            MaxTheme.text(localized("Unknown"), style: .caption, color: .textSecondary)
        }
    }
}
