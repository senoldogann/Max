import SwiftUI

/// One Markdown block ready to draw: its inline Markdown already parsed and
/// styled, so a view body only lays it out.
enum StyledMarkdownBlock: Equatable {
    case heading(level: Int, text: AttributedString)
    case paragraph(AttributedString)
    case bullet(text: AttributedString, indent: Int)
    case numbered(number: Int, text: AttributedString, indent: Int)
    case code(String)
    case rule
}

/// A styled block with the gap above it.
struct StyledMarkdownRow: Equatable {
    let block: StyledMarkdownBlock
    let spacingAbove: CGFloat
}

/// What the styling of a Markdown text depends on besides the text.
///
/// The colors are the theme's cached tokens, so the same token compares
/// equal from one body to the next and a cached rendering is found again.
struct MarkdownStyle: Hashable {
    /// False renders the whole text as one inline paragraph, list markers and all.
    let lists: Bool
    let linkColor: Color
    /// Inline code's color; nil keeps the surrounding text's.
    let codeForeground: Color?
}

/// The text split into blocks, each with its inline Markdown styled: links
/// in the link color, inline code in the code face, bare `#123` references
/// in the link color. Pure, so the tests compare its output directly.
func styledMarkdownRows(_ content: String, style: MarkdownStyle) -> [StyledMarkdownRow] {
    let blocks = style.lists ? markdownBlocks(content) : [.paragraph(content)]
    return blocks.enumerated().map { index, block in
        StyledMarkdownRow(
            block: styledBlock(block, style: style),
            spacingAbove: markdownBlockSpacing(above: index > 0 ? blocks[index - 1] : nil, block: block)
        )
    }
}

private func styledBlock(_ block: MarkdownBlock, style: MarkdownStyle) -> StyledMarkdownBlock {
    switch block {
    case .heading(let level, let text):
        .heading(level: level, text: styledInline(text, style: style))
    case .paragraph(let text):
        .paragraph(styledInline(text, style: style))
    case .bullet(let text, let indent):
        .bullet(text: styledInline(text, style: style), indent: indent)
    case .numbered(let number, let text, let indent):
        .numbered(number: number, text: styledInline(text, style: style), indent: indent)
    case .code(let text):
        .code(text)
    case .rule:
        .rule
    }
}

/// The text with its inline Markdown, links in the link color and code in
/// the code face.
func styledInline(_ text: String, style: MarkdownStyle) -> AttributedString {
    var attributed = MarkdownInline.attributed(text)
    let references = MarkdownInline.referenceRanges(in: attributed)
    let runs = attributed.runs.map { ($0.range, $0.link, $0.inlinePresentationIntent) }
    for (range, link, intent) in runs {
        if link != nil {
            attributed[range].foregroundColor = style.linkColor
            attributed[range].underlineStyle = .none
        } else if intent?.contains(.code) == true {
            attributed[range].font = MaxTheme.TextStyle.code.font
            if let codeForeground = style.codeForeground {
                attributed[range].foregroundColor = codeForeground
            }
        }
    }
    for range in references {
        attributed[range].foregroundColor = style.linkColor
    }
    return attributed
}

/// Styled Markdown kept by text and style, so a bubble that redraws, or
/// scrolls back into view, does not parse its text again.
///
/// Main-actor state, read only from view bodies. A reply's text never
/// changes once its bubble shows, so an entry never goes stale; the cache
/// starts over when it holds `capacity` texts, which bounds its memory.
@MainActor
enum MarkdownRenderCache {
    private struct Key: Hashable {
        let content: String
        let style: MarkdownStyle
    }

    private static let capacity = 256
    private static var entries: [Key: [StyledMarkdownRow]] = [:]

    /// The styled rows for the text, parsed on the first call only.
    static func rows(for content: String, style: MarkdownStyle) -> [StyledMarkdownRow] {
        let key = Key(content: content, style: style)
        if let cached = entries[key] { return cached }
        let rows = styledMarkdownRows(content, style: style)
        if entries.count >= capacity {
            entries.removeAll(keepingCapacity: true)
        }
        entries[key] = rows
        return rows
    }
}
