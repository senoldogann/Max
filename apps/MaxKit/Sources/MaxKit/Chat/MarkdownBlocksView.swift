import SwiftUI

/// How big a heading renders: a chat bubble keeps every level at its
/// own text size in semibold (`body` on iOS, `macChatBody` on the Mac),
/// so a reply never grows a title larger than its own text;
/// a document gives level 1 the `profileName` size.
enum MarkdownHeadingScale {
    case bubble
    case document
}

/// Renders Markdown blocks the same way in a chat bubble and in a memory
/// document: headings, lists, tasks, quotes, tables, code, rules and every
/// inline style match.
///
/// Lines sit at the text style's own height (design: chat at 1.3x, which is
/// SF Pro's default leading plus one point; the Mac chat style carries its
/// 1.45 in `TextStyle.lineSpacing`); the rhythm comes from the gaps
/// between blocks, which `markdownBlockSpacing` sets.
struct MarkdownBlocksView: View {
    let content: String
    var headingScale = MarkdownHeadingScale.document
    /// False renders the whole text as one inline paragraph, list markers
    /// and all — the owner's bubble.
    var lists = true
    /// The paragraph text style: `body`, or `macChatBody` in a Mac bubble.
    var textStyle = MaxTheme.TextStyle.body
    var foreground: Color = MaxTheme.TextStyle.body.colorToken.color
    /// Inline code takes the secondary color, except on the owner's
    /// inverted bubble, where it keeps the bubble's ink.
    var codeForeground: Color? = MaxTheme.ColorToken.textSecondary.color
    /// Links take the `link` token; a chat bubble passes its theme's link color.
    var linkColor: Color = MaxTheme.ColorToken.link.color
    /// The fill code blocks and tables sit on. A document keeps the
    /// screen background; an assistant reply, whose text has no bubble
    /// (task 682), passes the card surface so blocks still read.
    var blockSurface: Color = MaxTheme.ColorToken.background.color
    /// True in a document viewer: rows lay out as they scroll into
    /// view, so opening a long file never lays out every row first
    /// (task 853). Chat bubbles keep the eager stack their height
    /// measurement rests on.
    var lazyRows = false

    var body: some View {
        MarkdownRowsView(
            rows: MarkdownRenderCache.rows(
                for: content,
                style: MarkdownStyle(lists: lists, linkColor: linkColor, codeForeground: codeForeground)
            ),
            headingScale: headingScale,
            foreground: foreground,
            textStyle: textStyle,
            blockSurface: blockSurface,
            lazyRows: lazyRows
        )
    }
}

/// Lays out styled rows top to bottom; a quote lays out its own rows the
/// same way beside its bar.
struct MarkdownRowsView: View {
    let rows: [StyledMarkdownRow]
    let headingScale: MarkdownHeadingScale
    let foreground: Color
    var textStyle = MaxTheme.TextStyle.body
    var blockSurface: Color = MaxTheme.ColorToken.background.color
    var lazyRows = false

    @ScaledMetric(relativeTo: .body) private var lineSpacing: CGFloat = 1
    /// The Mac chat size and its line spacing, scaling with Dynamic
    /// Type from `macChatBody`'s 16 pt / 3.4 pt base, so the 1.45 line
    /// height holds; the `body` style ignores both and scales itself.
    @ScaledMetric(relativeTo: .body) private var macChatSize: CGFloat = 16
    @ScaledMetric(relativeTo: .body) private var macLineSpacing: CGFloat = 3.4
    @ScaledMetric(relativeTo: .body) private var indentStep: CGFloat = 16
    @ScaledMetric(relativeTo: .body) private var checkboxSize: CGFloat = 16

    /// The paragraph font at the current Dynamic Type size.
    private var textFont: Font {
        textStyle.font(atScaledSize: macChatSize)
    }

    private var resolvedLineSpacing: CGFloat {
        switch textStyle {
        case .body: return lineSpacing
        case .macChatBody: return macLineSpacing
        default: return textStyle.lineSpacing
        }
    }

    var body: some View {
        if lazyRows {
            LazyVStack(alignment: .leading, spacing: 0) { rowViews }
        } else {
            VStack(alignment: .leading, spacing: 0) { rowViews }
        }
    }

    private var rowViews: some View {
        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
            blockView(row.block)
                .padding(.top, row.spacingAbove)
        }
    }

    @ViewBuilder
    private func blockView(_ block: StyledMarkdownBlock) -> some View {
        switch block {
        case .heading(let level, let text):
            inlineText(text, font: headingFont(level: level))
                .accessibilityAddTraits(.isHeader)
        case .paragraph(let text):
            inlineText(text, font: textFont)
        case .bullet(let text, let indent):
            listRow(text: text, indent: indent) { markerText("•") }
        case .numbered(let number, let text, let indent):
            listRow(text: text, indent: indent) { markerText("\(number).") }
        case .task(let done, let text, let indent):
            listRow(text: text, indent: indent) { MarkdownCheckbox(done: done, size: checkboxSize) }
        case .code(_, let text):
            codeBlock(text)
        case .quote(let inner):
            quote(inner)
        case .table(let table):
            MarkdownTableView(
                table: table, foreground: foreground, textStyle: textStyle,
                blockSurface: blockSurface
            )
        case .rule:
            Rectangle()
                .fill(MaxTheme.ColorToken.separator.color)
                .frame(height: 1)
                .frame(maxWidth: .infinity)
                .accessibilityHidden(true)
        }
    }

    private func headingFont(level: Int) -> Font {
        switch headingScale {
        case .bubble:
            // The bubble's own text size, semibold: on iOS that is the
            // `rowTitle` size, and on the Mac it tracks `macChatBody`
            // instead of shrinking under it.
            return textFont.weight(.semibold)
        case .document:
            return level == 1 ? MaxTheme.TextStyle.profileName.font : MaxTheme.TextStyle.rowTitle.font
        }
    }

    private func markerText(_ marker: String) -> some View {
        Text(verbatim: marker)
            .font(textFont)
            .foregroundStyle(foreground)
    }

    private func listRow(
        text: AttributedString, indent: Int, @ViewBuilder marker: () -> some View
    ) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            marker()
            inlineText(text, font: textFont)
        }
        .padding(.leading, indentStep * CGFloat(indent))
    }

    /// A quote: its rows beside a 3 pt bar in the control stroke color, so
    /// the bar shows on both bubbles and a document page. The nested view
    /// is type-erased, because a quote may hold another quote.
    private func quote(_ rows: [StyledMarkdownRow]) -> some View {
        HStack(alignment: .top, spacing: 10) {
            RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                .fill(MaxTheme.ColorToken.controlStroke.color)
                .frame(width: 3)
                .accessibilityHidden(true)
            AnyView(MarkdownRowsView(
                rows: rows, headingScale: headingScale, foreground: foreground,
                textStyle: textStyle, blockSurface: blockSurface
            ))
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    /// A fenced block in the code face, on the block surface so it
    /// stands apart from the text around it, scrolling sideways instead
    /// of wrapping so the columns of a log stay aligned.
    private func codeBlock(_ text: String) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            Text(verbatim: text)
                .font(MaxTheme.TextStyle.code.font)
                .foregroundStyle(foreground)
                .fixedSize(horizontal: true, vertical: false)
                .padding(10)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            blockSurface,
            in: RoundedRectangle(cornerRadius: 10, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
    }

    /// The font goes on the text itself: a font set outside would lose to
    /// one set on the text.
    private func inlineText(_ text: AttributedString, font: Font) -> some View {
        Text(text)
            .font(font)
            .foregroundStyle(foreground)
            // The scaled 1 pt is the body chat spacing; `macChatBody`
            // carries its own spacing, scaled with its size so the 1.45
            // line height holds at every Dynamic Type size.
            .lineSpacing(resolvedLineSpacing)
    }
}

/// A task item's box: the goal checkbox's shape at text size, a
/// `controlStroke` outline while open and a `textPrimary` box with a check
/// once done.
struct MarkdownCheckbox: View {
    let done: Bool
    let size: CGFloat

    var body: some View {
        RoundedRectangle(cornerRadius: size / 4, style: .continuous)
            .strokeBorder(
                done ? MaxTheme.ColorToken.textPrimary.color : MaxTheme.ColorToken.controlStroke.color,
                lineWidth: 1.5
            )
            .frame(width: size, height: size)
            .overlay {
                if done {
                    MaxIcon.check.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .padding(size / 8)
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                }
            }
            // Sits the box on the text's x-height instead of its baseline.
            .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + size * 0.3 }
            .accessibilityLabel(Text(done ? localized("Checked", table: "Chat") : localized("Not checked", table: "Chat")))
    }
}
