import Foundation

/// The detail rows as drawn, with each verbatim `full_text` row (task
/// 361) previewed in place of the excerpt row with the same label; an
/// unmatched full-text row stands alone, so no text is hidden.
public func approvalDetailRows(
    _ details: [ApprovalDetail], fullText: [ApprovalFullTextRow] = [], locale: Locale
) -> [ApprovalDetailRow] {
    var unmatched = fullText
    var rows = details.map { detail -> ApprovalDetailRow in
        let label = approvalDetailLabelText(detail.label, locale: locale)
        if let index = unmatched.firstIndex(where: { $0.label == detail.label }) {
            let row = unmatched.remove(at: index)
            return ApprovalDetailRow(
                label: label,
                value: detail.sensitive ? "••••••••" : approvalFullTextRowValue(row)
            )
        }
        return ApprovalDetailRow(
            label: label, value: approvalDetailValue(detail, locale: locale)
        )
    }
    rows += unmatched.map { row in
        ApprovalDetailRow(
            label: approvalDetailLabelText(row.label, locale: locale),
            value: approvalFullTextRowValue(row)
        )
    }
    return rows
}

/// A full-text row as previewed: masked when sensitive, else cut.
private func approvalFullTextRowValue(_ row: ApprovalFullTextRow) -> String {
    row.sensitive ? "••••••••" : approvalFullTextPreview(row.value)
}

