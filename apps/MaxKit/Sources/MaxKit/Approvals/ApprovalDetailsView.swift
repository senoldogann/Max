import SwiftUI

/// The approval card's detail rows, whole and scrollable: what the owner
/// is approving is never truncated to fit the card (review-424). A shell
/// command arrives chunked across rows with its newlines and tabs as
/// visible markers; the rows scroll instead of cutting, on the chat
/// card, the iPhone approvals list and the Mac inspector alike, so no
/// surface offers Allow without the full text beside it.
///
/// A verbatim `full_text` row (task 361) previews in place of the
/// matching excerpt row, with a button opening the whole text; while
/// a cut row is unread, the caption says why Allow rests.
public struct ApprovalDetailsView: View {
    private let approvalID: String
    private let categories: [ApprovalCategory]
    private let details: [ApprovalDetail]
    private let fullText: [ApprovalFullTextRow]
    private let onDecide: ((Bool) -> Void)?
    @Environment(\.locale) private var locale

    public init(
        approvalID: String = "", categories: [ApprovalCategory], details: [ApprovalDetail],
        fullText: [ApprovalFullTextRow] = [], onDecide: ((Bool) -> Void)? = nil
    ) {
        self.approvalID = approvalID
        self.categories = categories
        self.details = details
        self.fullText = fullText
        self.onDecide = onDecide
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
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
            ApprovalFullTextReader(
                approvalID: approvalID, details: details, fullText: fullText, onDecide: onDecide
            )
        }
    }

    /// One Category row per category the approval covers, with the
    /// engine's detail rows around them.
    private var rows: [ApprovalDetailRow] {
        approvalCardRows(categories: categories, details: details, fullText: fullText, locale: locale)
    }
}

/// The way to read a cut full-text row whole (task 361): one "Read full
/// text" button per cut row, the sheet it opens, and the caption saying
/// why Allow rests while a cut row is unread. Shared by the detail rows
/// and the compact chat card, which folds its rows but never its gate.
public struct ApprovalFullTextReader: View {
    private let approvalID: String
    private let details: [ApprovalDetail]
    private let fullText: [ApprovalFullTextRow]
    private let onDecide: ((Bool) -> Void)?
    @Environment(\.locale) private var locale
    @State private var openRow: OpenRow?

    private struct OpenRow: Identifiable {
        let index: Int
        var id: Int { index }
    }

    public init(
        approvalID: String, details: [ApprovalDetail], fullText: [ApprovalFullTextRow],
        onDecide: ((Bool) -> Void)?
    ) {
        self.approvalID = approvalID
        self.details = details
        self.fullText = fullText
        self.onDecide = onDecide
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(cutRows.enumerated()), id: \.offset) { _, entry in
                Button {
                    openRow = OpenRow(index: entry.index)
                } label: {
                    MaxTheme.text(
                        localized("Read full text · \(lineCount(entry.row)) lines", table: "Approvals"),
                        style: .body, color: .textPrimary
                    )
                    .frame(maxWidth: .infinity, minHeight: 44)
                    // The secondary action wears glass like every other
                    // floating capsule (task 873, slice 3), with the flat
                    // `surfaceMuted` it replaces as the opaque fallback.
                    .maxGlassSurface(Capsule(), fill: .surfaceMuted)
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("approval-full-text-open")
            }
            if !approvalFullTextGateOpen(approvalID: approvalID, details: details, fullText: fullText) {
                MaxTheme.text(
                    localized("Read the full text to allow.", table: "Approvals"),
                    style: .caption, color: .textSecondary
                )
            }
        }
        .sheet(item: $openRow) { open in
            let row = fullText[open.index]
            ApprovalFullTextSheet(
                approvalID: approvalID,
                title: String(
                    localized: LocalizedStringResource(
                        "\(approvalDetailLabelText(row.label, locale: locale)) — full text",
                        table: "Approvals", locale: locale, bundle: .module
                    )
                ),
                row: row, details: details, fullText: fullText, onDecide: onDecide
            )
        }
    }

    /// The cut full-text rows, each with its index into `fullText`.
    private var cutRows: [(index: Int, row: ApprovalFullTextRow)] {
        fullText.enumerated().compactMap { index, row in
            !row.sensitive && approvalFullTextIsCut(row.value) ? (index, row) : nil
        }
    }

    private func lineCount(_ row: ApprovalFullTextRow) -> Int {
        row.value.components(separatedBy: "\n").count
    }
}
