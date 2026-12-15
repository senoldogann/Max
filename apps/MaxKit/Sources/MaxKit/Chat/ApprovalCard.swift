import SwiftUI

/// The card Max shows in the chat before a risky action: what it wants to
/// do, where and with which account or app, and Allow and Deny while the
/// decision is the owner's.
///
/// The title is worded here from the engine's closed title kind and its
/// typed arguments; the engine's English debug summary is never shown.
/// Detail values are untrusted text, so they render verbatim, never as
/// Markdown or links, except a bundle id, which reads as its app name,
/// and an action id, which reads as its words. A sensitive detail row
/// renders as a mask whatever value arrived. An unknown category is a
/// neutral card with only Deny enabled: this build cannot describe the
/// action, so it never offers to allow it.
public struct ApprovalCard: View {
    private let approval: ChatApproval
    private let onDecide: (Bool, ApprovalScope?) -> Void
    @Environment(\.locale) private var locale

    public init(
        approval: ChatApproval, onDecide: @escaping (Bool, ApprovalScope?) -> Void
    ) {
        self.approval = approval
        self.onDecide = onDecide
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            header
            ApprovalDetailsView(categories: approval.categories, details: approval.details)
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
        }
    }

    private var cardIcon: MaxIcon {
        approval.icon.map(approvalIconGlyph) ?? approvalCategoryIcon(approval.category)
    }

    /// Whether the approval offers Allow (`approvalOffersAllow`): when a
    /// covered category is one this build does not know, the card is
    /// neutral and only Deny is enabled, however specific the primary
    /// category is.
    private var offersAllow: Bool {
        approvalOffersAllow(approval)
    }

    @ViewBuilder
    private var footer: some View {
        switch approval.status {
        case .pending:
            VStack(alignment: .leading, spacing: 8) {
                if !offersAllow {
                    MaxTheme.text(
                        localized("Max asks about an action this app does not know yet; update this app to allow it.", table: "Chat"),
                        style: .caption, color: .textSecondary
                    )
                }
                VStack(spacing: 4) {
                    ChatCardButton(title: localized("Allow", table: "Shared"), fill: .link, ink: nil) {
                        onDecide(true, approval.scopeOffered ? .once : nil)
                    }
                    .disabled(approval.isDeciding || !offersAllow)
                    .accessibilityIdentifier("approval-card-allow")
                    // The run grant (task 392): only where the engine
                    // offered it, quieter than Allow, never the accent.
                    if approval.scopeOffered {
                        ChatCardButton(
                            title: localized("Allow for this run", table: "Chat"),
                            fill: .surfaceMuted, ink: .textPrimary
                        ) { onDecide(true, .run) }
                        .disabled(approval.isDeciding || !offersAllow)
                        .accessibilityIdentifier("approval-card-allow-run")
                    }
                    Button {
                        onDecide(false, nil)
                    } label: {
                        MaxTheme.text(localized("Deny", table: "Chat"), style: .body, color: .textPrimary)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(approval.isDeciding)
                    .accessibilityIdentifier("approval-card-deny")
                }
                if approval.scopeOffered {
                    MaxTheme.text(
                        localized("Mac control only, until this run ends. Sending, deleting and payments still ask.", table: "Chat"),
                        style: .caption, color: .textSecondary
                    )
                }
                if let error = approval.decisionError {
                    MaxTheme.verbatim(error, style: .caption)
                        .textSelection(.enabled)
                }
            }
        case .allowed:
            MaxTheme.text(localized("Allowed", table: "Shared"), style: .caption, color: .textSecondary)
        case .denied:
            MaxTheme.text(localized("Denied", table: "Shared"), style: .caption, color: .textSecondary)
        case .expired:
            MaxTheme.text(localized("Expired", table: "Shared"), style: .caption, color: .textSecondary)
        case .unknown:
            MaxTheme.text(localized("Unknown", table: "Shared"), style: .caption, color: .textSecondary)
        }
    }
}
