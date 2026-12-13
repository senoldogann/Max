import CoreGraphics
import Foundation

/// One block of the Markdown chat and memory documents render. The text
/// inside a heading, paragraph, list item or table cell still carries its
/// inline Markdown; `styledInline` styles that. Code is kept exactly as
/// written.
enum MarkdownBlock: Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    case bullet(text: String, indent: Int)
    case numbered(number: Int, text: String, indent: Int)
    /// A `- [ ]` or `- [x]` item.
    case task(done: Bool, text: String, indent: Int)
    /// A fenced block; `language` is the first word after the opening fence.
    case code(language: String?, text: String)
    /// The blocks between `>` markers; a quote inside holds its own `.quote`.
    case quote([MarkdownBlock])
    case table(MarkdownTable)
    case rule
}

/// Quotes nest at most this deep; deeper `>` markers stay text, so no reply
/// can make the parser or the renderer recurse without bound.
let markdownMaxQuoteDepth = 8

/// Splits GitHub-flavoured Markdown into blocks, line by line.
///
/// "- item", "* item", "+ item" and "• item" are bullets, "- [ ] item" and
/// "- [x] item" are tasks, "1. item" and "1) item" keep their number. An item
/// indented past the item above nests one level under it, whatever the
/// width of the indent; an indented line that starts no item continues the
/// item above it. "# Title" to "###### Title" are headings, a line of three
/// or more `-`, `*` or `_` is a rule, lines between two ``` or ~~~ fences
/// are one code block (an unclosed fence runs to the end), `>` lines are a
/// quote, and a pipe row over a `---|:---:` delimiter row starts a table.
/// Blank lines separate paragraphs.
///
/// Chat replies differ from CommonMark on purpose: a line under a paragraph
/// stays a line instead of joining it, so `-` or `===` under text never
/// turns it into a heading, and "2026. yıl" stays text, not a list from 2026.
/// Anything unrecognised is a paragraph, so no input fails to render. The
/// parser is pure, so the tests cover it without a view.
func markdownBlocks(_ content: String) -> [MarkdownBlock] {
    let lines = content.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
        .map { expandingLeadingTabs(String($0)) }
    return markdownBlocks(lines: lines, depth: 0)
}

/// The blocks in `lines`, inside `depth` quotes.
func markdownBlocks(lines: [String], depth: Int) -> [MarkdownBlock] {
    var builder = MarkdownBlockBuilder()
    var index = 0
    while index < lines.count {
        index = builder.consume(lines: lines, at: index, depth: depth)
    }
    builder.flushParagraph()
    return builder.blocks
}

/// The space above `block` when `previous` sits right above it: list items
/// stay close together, a heading stays close to what it introduces, and
/// every other pair of blocks gets a paragraph gap. Nil above means the
/// block is the first one.
func markdownBlockSpacing(above previous: MarkdownBlock?, block: MarkdownBlock) -> CGFloat {
    guard let previous else { return 0 }
    if isMarkdownListItem(previous), isMarkdownListItem(block) {
        return 4
    }
    if case .heading = previous {
        return 6
    }
    return 10
}

private func isMarkdownListItem(_ block: MarkdownBlock) -> Bool {
    switch block {
    case .bullet, .numbered, .task: true
    case .heading, .paragraph, .code, .quote, .table, .rule: false
    }
}

/// The parse in progress: the blocks so far, the open paragraph, and the
/// indents of the list items the next item may nest under.
private struct MarkdownBlockBuilder {
    var blocks: [MarkdownBlock] = []
    var paragraph: [String] = []
    var listIndents: [Int] = []
    var canContinueItem = false

    /// Reads the block that starts at `index` and returns the index of the
    /// first line after it.
    mutating func consume(lines: [String], at index: Int, depth: Int) -> Int {
        let line = lines[index]
        let trimmed = String(line.drop(while: { $0 == " " }))
        let spaces = line.count - trimmed.count
        if trimmed.allSatisfy(\.isWhitespace) {
            flushParagraph()
            canContinueItem = false
            return index + 1
        }
        if let fence = markdownFence(trimmed) {
            let code = markdownFencedCode(lines: lines, after: index, fence: fence, indent: spaces)
            append(.code(language: fence.language, text: code.text))
            return code.next
        }
        if depth < markdownMaxQuoteDepth, trimmed.hasPrefix(">") {
            let quote = markdownQuoteLines(lines: lines, from: index)
            append(.quote(markdownBlocks(lines: quote.lines, depth: depth + 1)))
            return quote.next
        }
        if let table = markdownTable(lines: lines, at: index) {
            append(.table(table.table))
            return table.next
        }
        consumeLine(line, trimmed: trimmed, spaces: spaces)
        return index + 1
    }

    mutating func flushParagraph() {
        guard !paragraph.isEmpty else { return }
        // Trailing spaces mark a hard break, and every line break in a
        // chat paragraph already shows as one.
        let lines = paragraph.map { String($0.reversed().drop(while: { $0 == " " }).reversed()) }
        blocks.append(.paragraph(lines.joined(separator: "\n")))
        paragraph = []
    }

    private mutating func consumeLine(_ line: String, trimmed: String, spaces: Int) {
        if isMarkdownRule(trimmed) {
            append(.rule)
        } else if let heading = markdownHeading(trimmed) {
            append(heading)
        } else if let item = markdownListItem(trimmed) {
            flushParagraph()
            let nesting = markdownListLevel(indents: listIndents, spaces: spaces)
            listIndents = nesting.indents
            blocks.append(item.block(indent: nesting.level))
            canContinueItem = true
        } else if spaces > 0, canContinueItem, paragraph.isEmpty, let last = blocks.last,
            let continued = markdownContinuing(last, with: trimmed)
        {
            blocks[blocks.count - 1] = continued
        } else {
            paragraph.append(line)
            canContinueItem = false
            if spaces == 0 { listIndents = [] }
        }
    }

    /// Ends the paragraph and any list, then adds `block`.
    private mutating func append(_ block: MarkdownBlock) {
        flushParagraph()
        blocks.append(block)
        listIndents = []
        canContinueItem = false
    }
}

/// The list indents after an item indented by `spaces`, and the item's
/// level: deeper than the item above nests one level, as deep as an
/// earlier item is its sibling.
func markdownListLevel(indents: [Int], spaces: Int) -> (indents: [Int], level: Int) {
    var stack = indents
    while let last = stack.last, last > spaces {
        stack.removeLast()
    }
    if stack.last != spaces {
        stack.append(spaces)
    }
    return (stack, stack.count - 1)
}

/// A tab in the indent counts as four spaces, so tab-indented lists nest.
private func expandingLeadingTabs(_ line: String) -> String {
    guard line.first == "\t" || line.first == " " else { return line }
    let indent = line.prefix(while: { $0 == "\t" || $0 == " " })
    let width = indent.reduce(0) { $0 + ($1 == "\t" ? 4 : 1) }
    return String(repeating: " ", count: width) + line.dropFirst(indent.count)
}
