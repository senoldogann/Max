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
            MaxIcon.shieldCheck.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(
                    width: MaxTheme.Spacing.rowIconColumn,
                    height: MaxTheme.Spacing.rowIconColumn
                )
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color,
                    in: RoundedRectangle(cornerRadius: 12, style: .continuous)
                )
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(approval.category.label, style: .rowTitle, color: .textPrimary)
                MaxTheme.text(approval.summary, style: .body, color: .textPrimary)
                    .textSelection(.enabled)
            }
        }
    }

    @ViewBuilder
    private var footer: some View {
        switch approval.status {
        case .pending:
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    Button("Allow") { onDecide(true) }
                        .buttonStyle(.borderedProminent)
                    Button("Deny") { onDecide(false) }
                        .buttonStyle(.bordered)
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
