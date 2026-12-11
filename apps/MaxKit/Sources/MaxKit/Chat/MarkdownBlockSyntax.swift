import Foundation

/// The line-level rules `markdownBlocks` reads: rules, headings, list
/// items, code fences and quote markers. Each takes a line with its
/// indent already removed.

/// An opening code fence: three or more backticks or tildes, then an
/// optional language.
struct MarkdownFence: Equatable {
    let marker: Character
    let length: Int
    let language: String?
}

/// A list item's marker and its text.
struct MarkdownListItem: Equatable {
    enum Kind: Equatable {
        case bullet
        case numbered(Int)
        case task(done: Bool)
    }

    let kind: Kind
    let text: String

    func block(indent: Int) -> MarkdownBlock {
        switch kind {
        case .bullet: .bullet(text: text, indent: indent)
        case .numbered(let number): .numbered(number: number, text: text, indent: indent)
        case .task(let done): .task(done: done, text: text, indent: indent)
        }
    }
}

func isMarkdownRule(_ line: String) -> Bool {
    let marks = line.filter { $0 != " " }
    guard marks.count >= 3, let first = marks.first, "-*_".contains(first) else { return false }
    return marks.allSatisfy { $0 == first }
}

/// "## Title" and "## Title ##" are level 2 headings; "#tag" and a lone
/// "#" stay text.
func markdownHeading(_ line: String) -> MarkdownBlock? {
    let level = line.prefix(while: { $0 == "#" }).count
    guard (1...6).contains(level), line.dropFirst(level).first == " " else { return nil }
    var text = line.dropFirst(level + 1).trimmingCharacters(in: .whitespaces)
    let closing = text.reversed().prefix(while: { $0 == "#" }).count
    if closing > 0, closing == text.count || text.dropLast(closing).last == " " {
        text = text.dropLast(closing).trimmingCharacters(in: .whitespaces)
    }
    return text.isEmpty ? nil : .heading(level: level, text: text)
}

func markdownListItem(_ line: String) -> MarkdownListItem? {
    for marker in ["- ", "* ", "+ ", "• "] where line.hasPrefix(marker) {
        let text = String(line.dropFirst(marker.count))
        return markdownTask(text) ?? MarkdownListItem(kind: .bullet, text: text)
    }
    let digits = line.prefix(while: { $0.isASCII && $0.isNumber })
    // Three digits at most, so a year opening a sentence stays text.
    guard !digits.isEmpty, digits.count <= 3, let number = Int(digits) else { return nil }
    let rest = line.dropFirst(digits.count)
    guard rest.hasPrefix(". ") || rest.hasPrefix(") ") else { return nil }
    return MarkdownListItem(kind: .numbered(number), text: String(rest.dropFirst(2)))
}

private func markdownTask(_ text: String) -> MarkdownListItem? {
    let box = text.prefix(3)
    guard box == "[ ]" || box == "[x]" || box == "[X]" else { return nil }
    let rest = text.dropFirst(3)
    guard rest.isEmpty || rest.first == " " else { return nil }
    return MarkdownListItem(kind: .task(done: box != "[ ]"), text: String(rest.drop(while: { $0 == " " })))
}

/// The item with an indented line added to its text; nil for a block
/// that is not a list item.
func markdownContinuing(_ block: MarkdownBlock, with line: String) -> MarkdownBlock? {
    switch block {
    case .bullet(let text, let indent):
        .bullet(text: text + " " + line, indent: indent)
    case .numbered(let number, let text, let indent):
        .numbered(number: number, text: text + " " + line, indent: indent)
    case .task(let done, let text, let indent):
        .task(done: done, text: text + " " + line, indent: indent)
    case .heading, .paragraph, .code, .quote, .table, .rule:
        nil
    }
}

func markdownFence(_ line: String) -> MarkdownFence? {
    guard let marker = line.first, marker == "`" || marker == "~" else { return nil }
    let length = line.prefix(while: { $0 == marker }).count
    guard length >= 3 else { return nil }
    let info = line.dropFirst(length).trimmingCharacters(in: .whitespaces)
    // "```x```" on one line is inline code, not a fence.
    if marker == "`", info.contains("`") { return nil }
    let language = info.split(separator: " ").first.map(String.init)
    return MarkdownFence(marker: marker, length: length, language: language)
}

/// The code after the opening fence at `index`, with the fence's own indent
/// removed from each line, and the index of the first line after the
/// closing fence. An unclosed fence runs to the end.
func markdownFencedCode(
    lines: [String], after index: Int, fence: MarkdownFence, indent: Int
) -> (text: String, next: Int) {
    var body: [String] = []
    var next = index + 1
    while next < lines.count {
        let line = lines[next]
        let trimmed = line.drop(while: { $0 == " " })
        let closing = trimmed.prefix(while: { $0 == fence.marker }).count
        if closing >= fence.length, trimmed.dropFirst(closing).allSatisfy(\.isWhitespace) {
            return (body.joined(separator: "\n"), next + 1)
        }
        let removable = min(indent, line.count - trimmed.count)
        body.append(String(line.dropFirst(removable)))
        next += 1
    }
    return (body.joined(separator: "\n"), next)
}

/// The run of `>` lines from `index`, each without its marker and the one
/// space after it, and the index of the first line after the run.
func markdownQuoteLines(lines: [String], from index: Int) -> (lines: [String], next: Int) {
    var inner: [String] = []
    var next = index
    while next < lines.count {
        let trimmed = lines[next].drop(while: { $0 == " " })
        guard trimmed.first == ">" else { break }
        let rest = trimmed.dropFirst()
        inner.append(String(rest.first == " " ? rest.dropFirst() : rest))
        next += 1
    }
    return (inner, next)
}
