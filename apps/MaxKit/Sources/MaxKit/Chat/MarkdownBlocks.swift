import Foundation
import SwiftUI

/// One block of the Markdown chat and memory documents render: a paragraph,
/// a list item, or (in documents only) a heading. The text inside a block
/// still carries its inline Markdown; `MarkdownInline` styles that.
enum MarkdownBlock: Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    case bullet(text: String, indent: Int)
    case numbered(number: Int, text: String, indent: Int)
}

/// Splits Markdown into blocks, line by line.
///
/// "- item", "* item" and "• item" are bullets, "1. item" and "1) item"
/// keep their number, and leading spaces indent a list item one level per
/// two spaces. An indented line that starts no item continues the item
/// above it. Headings parse only where `headings` is set, so a chat bubble
/// never grows one. Blank lines separate paragraphs. The parser is pure,
/// so the tests cover it without a view.
func markdownBlocks(_ content: String, headings: Bool) -> [MarkdownBlock] {
    var blocks: [MarkdownBlock] = []
    var paragraph: [String] = []
    var canContinueItem = false

    func flushParagraph() {
        if !paragraph.isEmpty {
            blocks.append(.paragraph(paragraph.joined(separator: "\n")))
            paragraph = []
        }
    }

    for line in content.components(separatedBy: .newlines) {
        let trimmed = line.drop(while: { $0 == " " })
        let indent = (line.count - trimmed.count) / 2
        if trimmed.isEmpty {
            flushParagraph()
            canContinueItem = false
        } else if headings, let heading = markdownHeading(String(trimmed)) {
            flushParagraph()
            blocks.append(heading)
            canContinueItem = false
        } else if let bullet = markdownBullet(String(trimmed)) {
            flushParagraph()
            blocks.append(.bullet(text: bullet, indent: indent))
            canContinueItem = true
        } else if let numbered = markdownNumbered(String(trimmed)) {
            flushParagraph()
            blocks.append(.numbered(number: numbered.number, text: numbered.text, indent: indent))
            canContinueItem = true
        } else if indent > 0, canContinueItem, let last = blocks.last, paragraph.isEmpty,
            let continued = continuing(last, with: String(trimmed))
        {
            blocks[blocks.count - 1] = continued
        } else {
            paragraph.append(line)
            canContinueItem = false
        }
    }
    flushParagraph()
    return blocks
}

private func markdownHeading(_ line: String) -> MarkdownBlock? {
    let level = line.prefix(while: { $0 == "#" }).count
    guard (1...6).contains(level), line.dropFirst(level).first == " " else { return nil }
    return .heading(level: level, text: String(line.dropFirst(level + 1)))
}

private func markdownBullet(_ line: String) -> String? {
    for marker in ["- ", "* ", "• "] where line.hasPrefix(marker) {
        return String(line.dropFirst(marker.count))
    }
    return nil
}

private func markdownNumbered(_ line: String) -> (number: Int, text: String)? {
    let digits = line.prefix(while: \.isNumber)
    // Three digits at most, so a year opening a sentence stays text.
    guard !digits.isEmpty, digits.count <= 3, let number = Int(digits) else { return nil }
    let rest = line.dropFirst(digits.count)
    guard rest.hasPrefix(". ") || rest.hasPrefix(") ") else { return nil }
    return (number, String(rest.dropFirst(2)))
}

private func continuing(_ block: MarkdownBlock, with line: String) -> MarkdownBlock? {
    switch block {
    case .bullet(let text, let indent):
        .bullet(text: text + " " + line, indent: indent)
    case .numbered(let number, let text, let indent):
        .numbered(number: number, text: text + " " + line, indent: indent)
    case .heading, .paragraph:
        nil
    }
}

/// Renders Markdown blocks the same way in a chat bubble and in a memory
/// document: bullets, numbers, bold, italics and inline code all match.
struct MarkdownBlocksView: View {
    let content: String
    var headings = false
    /// False renders the whole text as one inline paragraph, list markers
    /// and all — the owner's bubble.
    var lists = true
    var foreground: Color = MaxTheme.TextStyle.body.colorToken.color
    /// Inline code takes the secondary color, except on the owner's
    /// inverted bubble, where it keeps the bubble's ink.
    var codeForeground: Color? = MaxTheme.ColorToken.textSecondary.color
    /// Links take the `link` token; a chat bubble passes its theme's link color.
    var linkColor: Color = MaxTheme.ColorToken.link.color

    @ScaledMetric(relativeTo: .body) private var lineSpacing: CGFloat = 5
    @ScaledMetric(relativeTo: .body) private var indentStep: CGFloat = 16

    private var blocks: [MarkdownBlock] {
        lists ? markdownBlocks(content, headings: headings) : [.paragraph(content)]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(blocks.enumerated()), id: \.offset) {
                _, block in
                blockView(block)
            }
        }
    }

    @ViewBuilder
    private func blockView(_ block: MarkdownBlock) -> some View {
        switch block {
        case .heading(let level, let text):
            inlineText(text)
                .font(level == 1 ? MaxTheme.TextStyle.profileName.font : MaxTheme.TextStyle.rowTitle.font)
        case .paragraph(let text):
            inlineText(text)
        case .bullet(let text, let indent):
            listRow(marker: "•", text: text, indent: indent)
        case .numbered(let number, let text, let indent):
            listRow(marker: "\(number).", text: text, indent: indent)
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
