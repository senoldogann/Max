import SwiftUI

/// The card Max shows in the chat before a risky action: the category, what
/// it wants to do, and Allow and Deny while the decision is the owner's.
///
/// The summary is untrusted text, so it is shown verbatim, never as Markdown
/// or links.
public struct ApprovalCard: View {
    private let approval: ChatApproval
    private let onDecide: (Bool) -> Void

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
            ChatCardIcon(icon: categoryIcon)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text("Allow Max to continue?", style: .rowTitle)
                MaxTheme.text(approval.summary, style: .rowSubtitle)
                    .textSelection(.enabled)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var categoryIcon: MaxIcon {
        switch approval.category {
        case .payment: .wallet
        case .send: .send
        case .delete: .fileText
        case .systemSettings: .settings
        }
    }

    private var details: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            MaxTheme.text("Category", style: .caption)
            MaxTheme.text(approval.category.label, style: .caption, color: .textPrimary)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: RoundedRectangle(cornerRadius: 16))
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var footer: some View {
        switch approval.status {
        case .pending:
            VStack(alignment: .leading, spacing: 8) {
                VStack(spacing: 4) {
                    ChatCardButton(title: "Allow", fill: .link, ink: nil) { onDecide(true) }
                    Button {
                        onDecide(false)
                    } label: {
                        MaxTheme.text("Deny", style: .body, color: .textPrimary)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
                .disabled(approval.isDeciding)
                if let error = approval.decisionError {
                    MaxTheme.text(error, style: .caption, color: .destructive)
                        .textSelection(.enabled)
                }
            }
        case .allowed:
            MaxTheme.text("Allowed", style: .caption, color: .textSecondary)
        case .denied:
            MaxTheme.text("Denied", style: .caption, color: .textSecondary)
        case .expired:
            MaxTheme.text("Expired", style: .caption, color: .textSecondary)
        }
    }
}
