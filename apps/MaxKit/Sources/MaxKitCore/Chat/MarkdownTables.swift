import Foundation

/// How a table column lines up its cells: `:---` leading (the default),
/// `:---:` centered, `---:` trailing.
package enum MarkdownColumnAlignment: Equatable, Sendable {
    case leading
    case center
    case trailing
}

/// A GitHub-flavoured pipe table. Every row has exactly one cell per
/// column: a short row is padded with empty cells and a long row loses
/// the cells past the last column. Cells keep their inline Markdown, with
/// `\|` already turned into a plain pipe.
package struct MarkdownTable: Equatable {
    package let alignments: [MarkdownColumnAlignment]
    package let header: [String]
    package let rows: [[String]]

    package init(alignments: [MarkdownColumnAlignment], header: [String], rows: [[String]]) {
        self.alignments = alignments
        self.header = header
        self.rows = rows
    }
}

/// The table whose header row is `lines[index]`, and the index of the first
/// line after it; nil unless the next line is a delimiter row with one
/// cell per header cell. The rows run until a line without a pipe, so a
/// sentence right under a table stays a sentence.
package func markdownTable(lines: [String], at index: Int) -> (table: MarkdownTable, next: Int)? {
    guard index + 1 < lines.count else { return nil }
    let headerLine = lines[index]
    let delimiterLine = lines[index + 1]
    guard headerLine.contains("|") || delimiterLine.contains("|"),
        let alignments = markdownTableAlignments(delimiterLine)
    else { return nil }
    let header = markdownTableCells(headerLine)
    guard header.count == alignments.count else { return nil }
    var rows: [[String]] = []
    var next = index + 2
    while next < lines.count, lines[next].contains("|") {
        rows.append(fitting(markdownTableCells(lines[next]), count: header.count))
        next += 1
    }
    return (MarkdownTable(alignments: alignments, header: header, rows: rows), next)
}

/// The cells of a pipe row, trimmed: the outer pipes are optional, and a
/// pipe after a backslash belongs to the cell, as GitHub reads it, even
/// inside a code span.
func markdownTableCells(_ line: String) -> [String] {
    var content = Substring(line.trimmingCharacters(in: .whitespaces))
    if content.first == "|" {
        content = content.dropFirst()
    }
    var cells: [String] = []
    var current = ""
    var escaped = false
    for character in content {
        if escaped {
            current.append(character)
            escaped = false
        } else if character == "\\" {
            current.append(character)
            escaped = true
        } else if character == "|" {
            cells.append(current)
            current = ""
        } else {
            current.append(character)
        }
    }
    if cells.isEmpty || !current.allSatisfy(\.isWhitespace) {
        cells.append(current)
    }
    return cells.map {
        $0.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "\\|", with: "|")
    }
}

/// The column alignments a delimiter row sets, or nil when the line is not
/// a delimiter row: every cell must be dashes with optional colons.
func markdownTableAlignments(_ line: String) -> [MarkdownColumnAlignment]? {
    let cells = markdownTableCells(line)
    var alignments: [MarkdownColumnAlignment] = []
    for cell in cells {
        let leading = cell.hasPrefix(":")
        let trailing = cell.count > 1 && cell.hasSuffix(":")
        let dashes = cell.dropFirst(leading ? 1 : 0).dropLast(trailing ? 1 : 0)
        guard !dashes.isEmpty, dashes.allSatisfy({ $0 == "-" }) else { return nil }
        alignments.append(leading && trailing ? .center : trailing ? .trailing : .leading)
    }
    return alignments.isEmpty ? nil : alignments
}

private func fitting(_ cells: [String], count: Int) -> [String] {
    cells.count >= count
        ? Array(cells.prefix(count))
        : cells + Array(repeating: "", count: count - cells.count)
}
