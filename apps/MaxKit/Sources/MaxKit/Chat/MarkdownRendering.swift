import SwiftUI

/// One Markdown block ready to draw: its inline Markdown already parsed and
/// styled, so a view body only lays it out.
enum StyledMarkdownBlock: Equatable {
    case heading(level: Int, text: AttributedString)
    case paragraph(AttributedString)
    case bullet(text: AttributedString, indent: Int)
    case numbered(number: Int, text: AttributedString, indent: Int)
    case task(done: Bool, text: AttributedString, indent: Int)
    case code(language: String?, text: String)
    case quote([StyledMarkdownRow])
    case table(StyledMarkdownTable)
    case rule
}

/// A table with every cell's inline Markdown styled.
struct StyledMarkdownTable: Equatable {
    let alignments: [MarkdownColumnAlignment]
    let header: [AttributedString]
    let rows: [[AttributedString]]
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
    styledMarkdownRows(blocks: style.lists ? markdownBlocks(content) : [.paragraph(content)], style: style)
}

/// The blocks styled, each with the gap above it.
func styledMarkdownRows(blocks: [MarkdownBlock], style: MarkdownStyle) -> [StyledMarkdownRow] {
    blocks.enumerated().map { index, block in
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
    case .task(let done, let text, let indent):
        .task(done: done, text: styledInline(text, style: style), indent: indent)
    case .code(let language, let text):
        .code(language: language, text: text)
    case .quote(let inner):
        .quote(styledMarkdownRows(blocks: inner, style: style))
    case .table(let table):
        .table(
            StyledMarkdownTable(
                alignments: table.alignments,
                header: table.header.map { styledInline($0, style: style) },
                rows: table.rows.map { row in row.map { styledInline($0, style: style) } }
            )
        )
    case .rule:
        .rule
    }
}

/// The text with its inline Markdown, links in the link color and code in
/// the code face. An image shows as a link to the image, named by its alt
/// text.
func styledInline(_ text: String, style: MarkdownStyle) -> AttributedString {
    var attributed = MarkdownInline.attributed(text)
    let references = MarkdownInline.referenceRanges(in: attributed)
    let runs = attributed.runs.map { ($0.range, $0.link ?? $0.imageURL, $0.inlinePresentationIntent) }
    for (range, link, intent) in runs {
        if let link {
            attributed[range].link = link
            attributed[range].imageURL = nil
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

/// Parsed and styled Markdown kept by text and style, so a bubble that
/// redraws, or scrolls back into view, does not parse its text again.
///
/// Main-actor state, read only from view bodies. A reply's text never
/// changes once its bubble shows, so an entry never goes stale; each table
/// starts over when it holds `capacity` texts, which bounds its memory.
@MainActor
enum MarkdownRenderCache {
    private struct Key: Hashable {
        let content: String
        let style: MarkdownStyle
    }

    private static let capacity = 256
    private static var parsedBlocks: [String: [MarkdownBlock]] = [:]
    private static var styledRows: [Key: [StyledMarkdownRow]] = [:]
    private static var spokenTexts: [String: String] = [:]

    /// The styled rows for the text, parsed on the first call only.
    static func rows(for content: String, style: MarkdownStyle) -> [StyledMarkdownRow] {
        let key = Key(content: content, style: style)
        if let cached = styledRows[key] { return cached }
        let parsed = style.lists ? blocks(for: content) : [.paragraph(content)]
        let styled = styledMarkdownRows(blocks: parsed, style: style)
        storing(styled, for: key, in: &styledRows)
        return styled
    }

    /// What VoiceOver reads for the text, in the app's language.
    static func spokenText(for content: String) -> String {
        if let cached = spokenTexts[content] { return cached }
        let text = markdownSpokenText(blocks(for: content), words: .localizedWords())
        storing(text, for: content, in: &spokenTexts)
        return text
    }

    private static func blocks(for content: String) -> [MarkdownBlock] {
        if let cached = parsedBlocks[content] { return cached }
        let parsed = markdownBlocks(content)
        storing(parsed, for: content, in: &parsedBlocks)
        return parsed
    }

    private static func storing<K: Hashable, V>(_ value: V, for key: K, in table: inout [K: V]) {
        if table.count >= capacity {
            table.removeAll(keepingCapacity: true)
        }
        table[key] = value
    }
}
