import SwiftUI

/// The approval card's detail rows, whole and scrollable: what the owner
/// is approving is never truncated to fit the card (review-424). A shell
/// command arrives chunked across rows with its newlines and tabs as
/// visible markers; the rows scroll instead of cutting, on the chat
/// card, the iPhone approvals list and the Mac inspector alike, so no
/// surface offers Allow without the full text beside it.
public struct ApprovalDetailsView: View {
    private let categories: [ApprovalCategory]
    private let details: [ApprovalDetail]
    @Environment(\.locale) private var locale

    public init(categories: [ApprovalCategory], details: [ApprovalDetail]) {
        self.categories = categories
        self.details = details
    }

    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    HStack(alignment: .firstTextBaseline, spacing: 12) {
                        MaxTheme.verbatim(row.label, style: .caption)
                            .frame(width: 96, alignment: .leading)
                        MaxTheme.verbatim(row.value, style: .caption, color: .textPrimary)
                            .lineLimit(nil)
                            .fixedSize(horizontal: false, vertical: true)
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

    /// One Category row per category the approval covers, with the
    /// engine's detail rows around them.
    private var rows: [ApprovalDetailRow] {
        approvalCardRows(categories: categories, details: details, locale: locale)
    }
}
