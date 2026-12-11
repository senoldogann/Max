import SwiftUI

/// How big a heading renders: a chat bubble keeps every level at
/// `rowTitle`, so a reply never grows a title larger than its own text;
/// a document gives level 1 the `profileName` size.
enum MarkdownHeadingScale {
    case bubble
    case document
}

/// Renders Markdown blocks the same way in a chat bubble and in a memory
/// document: headings, bullets, numbers, code, rules, bold, italics and
/// inline code all match.
///
/// Lines sit at the body text's own height (design: chat at 1.3x, which is
/// SF Pro's default leading plus one point); the rhythm comes from the gaps
/// between blocks, which `markdownBlockSpacing` sets.
struct MarkdownBlocksView: View {
    let content: String
    var headingScale = MarkdownHeadingScale.document
    /// False renders the whole text as one inline paragraph, list markers
    /// and all — the owner's bubble.
    var lists = true
    var foreground: Color = MaxTheme.TextStyle.body.colorToken.color
    /// Inline code takes the secondary color, except on the owner's
    /// inverted bubble, where it keeps the bubble's ink.
    var codeForeground: Color? = MaxTheme.ColorToken.textSecondary.color
    /// Links take the `link` token; a chat bubble passes its theme's link color.
    var linkColor: Color = MaxTheme.ColorToken.link.color

    @ScaledMetric(relativeTo: .body) private var lineSpacing: CGFloat = 1
    @ScaledMetric(relativeTo: .body) private var indentStep: CGFloat = 16

    private var blocks: [MarkdownBlock] {
        lists ? markdownBlocks(content) : [.paragraph(content)]
    }

    var body: some View {
        let blocks = blocks
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { index, block in
                blockView(block)
                    .padding(
                        .top,
                        markdownBlockSpacing(above: index > 0 ? blocks[index - 1] : nil, block: block)
                    )
            }
        }
    }

    @ViewBuilder
    private func blockView(_ block: MarkdownBlock) -> some View {
        switch block {
        case .heading(let level, let text):
            inlineText(text)
                .font(headingFont(level: level))
                .accessibilityAddTraits(.isHeader)
        case .paragraph(let text):
            inlineText(text)
        case .bullet(let text, let indent):
            listRow(marker: "•", text: text, indent: indent)
        case .numbered(let number, let text, let indent):
            listRow(marker: "\(number).", text: text, indent: indent)
        case .code(let text):
            codeBlock(text)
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
            return MaxTheme.TextStyle.rowTitle.font
        case .document:
            return level == 1 ? MaxTheme.TextStyle.profileName.font : MaxTheme.TextStyle.rowTitle.font
        }
    }

    private func listRow(marker: String, text: String, indent: Int) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(marker)
                .font(MaxTheme.TextStyle.body.font)
                .foregroundStyle(foreground)
            inlineText(text)
        }
        .padding(.leading, indentStep * CGFloat(indent))
    }

    /// A fenced block in the code face, on the screen's background so it
    /// stands apart from a bubble or a sheet, scrolling sideways instead
    /// of wrapping so the columns of a table or a log stay aligned.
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
            MaxTheme.ColorToken.background.color,
            in: RoundedRectangle(cornerRadius: 10, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
    }

    private func inlineText(_ text: String) -> some View {
        Text(styledInline(text))
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(foreground)
            .lineSpacing(lineSpacing)
    }

    /// The text with its inline Markdown, links in `linkColor` and
    /// code in the code face.
    private func styledInline(_ text: String) -> AttributedString {
        var attributed = MarkdownInline.attributed(text)
        let references = MarkdownInline.referenceRanges(in: attributed)
        let runs = attributed.runs.map { ($0.range, $0.link, $0.inlinePresentationIntent) }
        for (range, link, intent) in runs {
            if link != nil {
                attributed[range].foregroundColor = linkColor
                attributed[range].underlineStyle = .none
            } else if intent?.contains(.code) == true {
                attributed[range].font = MaxTheme.TextStyle.code.font
                if let codeForeground {
                    attributed[range].foregroundColor = codeForeground
                }
            }
        }
        for range in references {
            attributed[range].foregroundColor = linkColor
        }
        return attributed
    }
}
