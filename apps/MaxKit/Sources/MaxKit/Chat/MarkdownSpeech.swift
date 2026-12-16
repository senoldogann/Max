import Foundation

/// The words VoiceOver needs to read Markdown blocks aloud, already
/// localized, so `markdownSpokenText` stays pure.
struct MarkdownSpokenWords {
    let table: String
    let checked: String
    let unchecked: String
    /// "Row 2".
    let row: (Int) -> String
    /// "Column 3", for a column whose header is empty.
    let column: (Int) -> String

    /// The words in the app's language.
    static func localizedWords() -> MarkdownSpokenWords {
        MarkdownSpokenWords(
            table: String(localized: "Table", table: "Chat", bundle: .module),
            checked: String(localized: "Checked", table: "Chat", bundle: .module),
            unchecked: String(localized: "Not checked", table: "Chat", bundle: .module),
            row: { String(localized: "Row \($0)", table: "Chat", bundle: .module) },
            column: { String(localized: "Column \($0)", table: "Chat", bundle: .module) }
        )
    }
}

/// The blocks as VoiceOver reads them: the text without Markdown marks, a
/// task with its state, and a table row by row, each cell after its
/// column's header, so the listener hears the row and the column of every
/// value. Pure, so the tests compare its output directly.
func markdownSpokenText(_ blocks: [MarkdownBlock], words: MarkdownSpokenWords) -> String {
    blocks.map { spokenBlock($0, words: words) }
        .filter { !$0.isEmpty }
        .joined(separator: "\n")
}

private func spokenBlock(_ block: MarkdownBlock, words: MarkdownSpokenWords) -> String {
    switch block {
    case .heading(_, let text), .paragraph(let text), .bullet(let text, _):
        plainInline(text)
    case .numbered(let number, let text, _):
        "\(number). " + plainInline(text)
    case .task(let done, let text, _):
        (done ? words.checked : words.unchecked) + ", " + plainInline(text)
    case .code(_, let text):
        text
    case .quote(let inner):
        markdownSpokenText(inner, words: words)
    case .table(let table):
        spokenTable(table, words: words)
    case .rule:
        ""
    }
}

private func spokenTable(_ table: MarkdownTable, words: MarkdownSpokenWords) -> String {
    let headers = table.header.enumerated().map { index, cell in
        let header = plainInline(cell)
        return header.isEmpty ? words.column(index + 1) : header
    }
    let rows = table.rows.enumerated().map { index, row in
        // An empty cell is skipped; the header before each value says its column.
        let cells = zip(headers, row.map(plainInline)).filter { !$0.1.isEmpty }.map { $0.0 + ": " + $0.1 }
        return words.row(index + 1) + ". " + cells.joined(separator: ", ")
    }
    return ([words.table + ". " + headers.joined(separator: ", ")] + rows).joined(separator: "\n")
}

private func plainInline(_ text: String) -> String {
    String(MarkdownInline.attributed(text).characters)
}
