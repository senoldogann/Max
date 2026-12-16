import SwiftUI

/// A Markdown table: a hairline `separator` grid on the screen's
/// background, like a code block, with the header row in `surfaceMuted`
/// and semibold. A column is as wide as its widest cell up to a cap, past
/// which its cells wrap; a table wider than the bubble scrolls sideways
/// inside it and is never clipped, and a narrow one keeps its own width.
///
/// VoiceOver reads each cell with its row and column, and the header
/// cells as headers.
struct MarkdownTableView: View {
    let table: StyledMarkdownTable
    let foreground: Color
    var textStyle = MaxTheme.TextStyle.body
    var blockSurface: Color = MaxTheme.ColorToken.background.color

    @Environment(\.displayScale) private var displayScale
    @ScaledMetric(relativeTo: .body) private var cellHorizontalPadding: CGFloat = 12
    @ScaledMetric(relativeTo: .body) private var cellVerticalPadding: CGFloat = 8
    @ScaledMetric(relativeTo: .body) private var maxColumnWidth: CGFloat = 240
    /// The Mac chat size, scaling with Dynamic Type from `macChatBody`'s
    /// 16 pt base; the `body` style ignores it and scales itself.
    @ScaledMetric(relativeTo: .body) private var macChatSize: CGFloat = 16

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        MarkdownHuggingScroll {
            ScrollView(.horizontal) {
                MarkdownTableLayout(columns: table.alignments.count, maxColumnWidth: maxColumnWidth) {
                    ForEach(markdownTableCellItems(table)) { cell in
                        cellView(cell)
                    }
                }
            }
            .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        }
        .background(blockSurface, in: shape)
        .clipShape(shape)
        .overlay {
            shape.strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: hairline)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text(localized("Table", table: "Chat")))
    }

    private var hairline: CGFloat {
        1 / max(displayScale, 1)
    }

    private func cellView(_ cell: MarkdownTableCellItem) -> some View {
        Text(cell.text)
            .font(
                cell.row == 0
                    ? textStyle.font(atScaledSize: macChatSize).weight(.semibold)
                    : textStyle.font(atScaledSize: macChatSize)
            )
            .foregroundStyle(foreground)
            .multilineTextAlignment(textAlignment(cell.alignment))
            .padding(.horizontal, cellHorizontalPadding)
            .padding(.vertical, cellVerticalPadding)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: frameAlignment(cell.alignment))
            // An explicit rectangle: a bare style takes the table's rounded
            // container shape, which would round every header cell.
            .background {
                if cell.row == 0 { Rectangle().fill(MaxTheme.ColorToken.surfaceMuted.color) }
            }
            .overlay(alignment: .trailing) {
                if !cell.isLastColumn { gridLine.frame(width: hairline) }
            }
            .overlay(alignment: .bottom) {
                if !cell.isLastRow { gridLine.frame(height: hairline) }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(cell.text))
            .accessibilityValue(Text(cellPosition(cell)))
            .accessibilityAddTraits(cell.row == 0 ? .isHeader : [])
    }

    private var gridLine: some View {
        Rectangle().fill(MaxTheme.ColorToken.separator.color)
    }

    private func cellPosition(_ cell: MarkdownTableCellItem) -> LocalizedStringResource {
        cell.row == 0
            ? localized("Column \(cell.column)", table: "Chat")
            : localized("Row \(cell.row), column \(cell.column)", table: "Chat")
    }

    private func textAlignment(_ alignment: MarkdownColumnAlignment) -> TextAlignment {
        switch alignment {
        case .leading: .leading
        case .center: .center
        case .trailing: .trailing
        }
    }

    private func frameAlignment(_ alignment: MarkdownColumnAlignment) -> Alignment {
        switch alignment {
        case .leading: .topLeading
        case .center: .top
        case .trailing: .topTrailing
        }
    }
}

/// One cell of a table in reading order. Row 0 is the header; rows and
/// columns count from 1 for the listener, as VoiceOver says them.
struct MarkdownTableCellItem: Identifiable, Equatable {
    let id: Int
    let row: Int
    let column: Int
    let text: AttributedString
    let alignment: MarkdownColumnAlignment
    let isLastRow: Bool
    let isLastColumn: Bool
}

/// The header and body cells of the table, row by row.
func markdownTableCellItems(_ table: StyledMarkdownTable) -> [MarkdownTableCellItem] {
    let rows = [table.header] + table.rows
    let columns = table.alignments.count
    return rows.enumerated().flatMap { rowIndex, cells in
        cells.enumerated().map { columnIndex, text in
            MarkdownTableCellItem(
                id: rowIndex * columns + columnIndex,
                row: rowIndex,
                column: columnIndex + 1,
                text: text,
                alignment: table.alignments[columnIndex],
                isLastRow: rowIndex == rows.count - 1,
                isLastColumn: columnIndex == columns - 1
            )
        }
    }
}

/// The column widths for cells of the given ideal widths in reading
/// order: each column as wide as its widest cell, capped at `cap`.
func markdownTableColumnWidths(idealWidths: [CGFloat], columns: Int, cap: CGFloat) -> [CGFloat] {
    guard columns > 0 else { return [] }
    var widths = Array(repeating: CGFloat(0), count: columns)
    for (index, ideal) in idealWidths.enumerated() {
        widths[index % columns] = max(widths[index % columns], min(ceil(ideal), cap))
    }
    return widths
}

/// Places table cells in a grid: column widths from `markdownTableColumnWidths`,
/// each row as tall as its tallest cell at those widths. Every cell is
/// offered its whole slot, so its background and grid lines fill it. The
/// grid ignores the width it is offered: the scroll view around it gives
/// it all the width it asks for.
struct MarkdownTableLayout: Layout {
    let columns: Int
    let maxColumnWidth: CGFloat

    struct Metrics {
        let widths: [CGFloat]
        let heights: [CGFloat]
    }

    func makeCache(subviews: Subviews) -> Metrics {
        let widths = markdownTableColumnWidths(
            idealWidths: subviews.map { $0.sizeThatFits(.unspecified).width },
            columns: columns,
            cap: maxColumnWidth
        )
        guard columns > 0 else { return Metrics(widths: [], heights: []) }
        var heights = Array(repeating: CGFloat(0), count: (subviews.count + columns - 1) / columns)
        for (index, subview) in subviews.enumerated() {
            let size = subview.sizeThatFits(ProposedViewSize(width: widths[index % columns], height: nil))
            heights[index / columns] = max(heights[index / columns], ceil(size.height))
        }
        return Metrics(widths: widths, heights: heights)
    }

    func updateCache(_ cache: inout Metrics, subviews: Subviews) {
        cache = makeCache(subviews: subviews)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout Metrics) -> CGSize {
        CGSize(width: cache.widths.reduce(0, +), height: cache.heights.reduce(0, +))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout Metrics) {
        var y = bounds.minY
        for (row, height) in cache.heights.enumerated() {
            var x = bounds.minX
            for (column, width) in cache.widths.enumerated() where row * columns + column < subviews.count {
                subviews[row * columns + column].place(
                    at: CGPoint(x: x, y: y),
                    anchor: .topLeading,
                    proposal: ProposedViewSize(width: width, height: height)
                )
                x += width
            }
            y += height
        }
    }
}

/// Holds a horizontal scroll view at its content's width, or at the width
/// offered when the content is wider, so a narrow table does not stretch
/// its bubble and a wide one scrolls inside it.
struct MarkdownHuggingScroll: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let content = subviews.first else { return .zero }
        let ideal = content.sizeThatFits(.unspecified)
        return CGSize(width: proposal.width.map { min($0, ideal.width) } ?? ideal.width, height: ideal.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, anchor: .topLeading, proposal: ProposedViewSize(bounds.size))
    }
}
