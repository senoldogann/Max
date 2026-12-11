import CoreGraphics
import Foundation

/// One block of the Markdown chat and memory documents render: a heading, a
/// paragraph, a list item, a fenced code block or a horizontal rule. The
/// text inside a heading, paragraph or list item still carries its inline
/// Markdown; `MarkdownInline` styles that. Code is kept exactly as written.
enum MarkdownBlock: Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    case bullet(text: String, indent: Int)
    case numbered(number: Int, text: String, indent: Int)
    case code(String)
    case rule
}

/// Splits Markdown into blocks, line by line.
///
/// "- item", "* item" and "• item" are bullets, "1. item" and "1) item"
/// keep their number, and leading spaces indent a list item one level per
/// two spaces. An indented line that starts no item continues the item
/// above it. "# Title" to "###### Title" are headings, a line of three or
/// more `-`, `*` or `_` is a rule, and the lines between two ``` fences
/// are one code block (an unclosed fence runs to the end). Blank lines
/// separate paragraphs. The parser is pure, so the tests cover it without
/// a view.
func markdownBlocks(_ content: String) -> [MarkdownBlock] {
    var blocks: [MarkdownBlock] = []
    var paragraph: [String] = []
    var code: [String]?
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
        if let open = code {
            if trimmed.hasPrefix("```") {
                blocks.append(.code(open.joined(separator: "\n")))
                code = nil
            } else {
                code = open + [line]
            }
        } else if trimmed.hasPrefix("```") {
            flushParagraph()
            code = []
            canContinueItem = false
        } else if trimmed.isEmpty {
            flushParagraph()
            canContinueItem = false
        } else if isMarkdownRule(String(trimmed)) {
            flushParagraph()
            blocks.append(.rule)
            canContinueItem = false
        } else if let heading = markdownHeading(String(trimmed)) {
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
    if let open = code {
        blocks.append(.code(open.joined(separator: "\n")))
    }
    return blocks
}

/// The space above `block` when `previous` sits right above it: list items
/// stay close together, a heading stays close to what it introduces, and
/// every other pair of blocks gets a paragraph gap. Nil above means the
/// block is the first one.
func markdownBlockSpacing(above previous: MarkdownBlock?, block: MarkdownBlock) -> CGFloat {
    guard let previous else { return 0 }
    switch (previous, block) {
    case (.bullet, .bullet), (.bullet, .numbered), (.numbered, .bullet), (.numbered, .numbered):
        return 4
    case (.heading, _):
        return 6
    default:
        return 10
    }
}

private func isMarkdownRule(_ line: String) -> Bool {
    let marks = line.filter { $0 != " " }
    guard marks.count >= 3, let first = marks.first, "-*_".contains(first) else { return false }
    return marks.allSatisfy { $0 == first }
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
    case .heading, .paragraph, .code, .rule:
        nil
    }
}
