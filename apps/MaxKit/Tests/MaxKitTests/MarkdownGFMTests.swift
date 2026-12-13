import Foundation
import SwiftUI
import XCTest
@testable import MaxKit

/// Every GitHub-flavoured Markdown form a reply can use, one test each,
/// through the pure parser and the pure inline styling.
final class MarkdownGFMTests: XCTestCase {

    private let style = MarkdownStyle(lists: true, linkColor: .blue, codeForeground: nil)

    private let words = MarkdownSpokenWords(
        table: "Table", checked: "Checked", unchecked: "Not checked",
        row: { "Row \($0)" }, column: { "Column \($0)" }
    )

    private func plain(_ text: String) -> String {
        String(styledInline(text, style: style).characters)
    }

    // MARK: - Tables

    func testRealisticTurkishReplyWithAProductTable() throws {
        let reply = """
            İşte karşılaştırma:

            | Ürün | Fiyat | Stok | Not |
            |:-----|------:|:----:|-----|
            | **Kahve makinesi** | ₺4.299 | Var | En çok satan |
            | Öğütücü | ₺1.150 | Yok | `stok: 0` |
            | Filtre kağıdı | ₺89 | Var |

            Hangisini sepete ekleyeyim?
            """
        let blocks = markdownBlocks(reply)
        XCTAssertEqual(blocks.count, 3)
        XCTAssertEqual(blocks.first, .paragraph("İşte karşılaştırma:"))
        XCTAssertEqual(blocks.last, .paragraph("Hangisini sepete ekleyeyim?"))
        guard case .table(let table) = blocks[1] else { return XCTFail("no table: \(blocks)") }
        XCTAssertEqual(table.alignments, [.leading, .trailing, .center, .leading])
        XCTAssertEqual(table.header, ["Ürün", "Fiyat", "Stok", "Not"])
        XCTAssertEqual(table.rows, [
            ["**Kahve makinesi**", "₺4.299", "Var", "En çok satan"],
            ["Öğütücü", "₺1.150", "Yok", "`stok: 0`"],
            ["Filtre kağıdı", "₺89", "Var", ""],
        ])

        let rows = styledMarkdownRows(reply, style: style)
        guard case .table(let styled) = rows[1].block else { return XCTFail("no styled table") }
        let bold = try XCTUnwrap(styled.rows[0][0].runs.first?.inlinePresentationIntent)
        XCTAssertTrue(bold.contains(.stronglyEmphasized))
        XCTAssertEqual(String(styled.rows[1][3].characters), "stok: 0")
        XCTAssertEqual(markdownTableCellItems(styled).count, 16)

        XCTAssertEqual(
            markdownSpokenText(blocks, words: words),
            """
            İşte karşılaştırma:
            Table. Ürün, Fiyat, Stok, Not
            Row 1. Ürün: Kahve makinesi, Fiyat: ₺4.299, Stok: Var, Not: En çok satan
            Row 2. Ürün: Öğütücü, Fiyat: ₺1.150, Stok: Yok, Not: stok: 0
            Row 3. Ürün: Filtre kağıdı, Fiyat: ₺89, Stok: Var
            Hangisini sepete ekleyeyim?
            """
        )
    }

    func testPipeTableEscapesPipesAndFitsRaggedRows() {
        let blocks = markdownBlocks("a | b\n--- | :---:\n1 \\| 2 | `x\\|y` | extra\n| only |\nSonra.")
        XCTAssertEqual(blocks, [
            .table(MarkdownTable(
                alignments: [.leading, .center],
                header: ["a", "b"],
                rows: [["1 | 2", "`x|y`"], ["only", ""]]
            )),
            .paragraph("Sonra."),
        ])
        // A delimiter row with the wrong number of cells is no table.
        XCTAssertEqual(markdownBlocks("| a | b |\n|---|\n"), [.paragraph("| a | b |\n|---|")])
        // A paragraph over a plain rule stays a paragraph and a rule.
        XCTAssertEqual(markdownBlocks("a | b\n---"), [.paragraph("a | b"), .rule])
    }

    // MARK: - Quotes and lists

    func testNestedBlockquotes() {
        XCTAssertEqual(
            markdownBlocks("> Alıntı\n> - madde\n> > iç alıntı\n>> > en iç\n\nSon."),
            [
                .quote([
                    .paragraph("Alıntı"),
                    .bullet(text: "madde", indent: 0),
                    .quote([.paragraph("iç alıntı"), .quote([.paragraph("en iç")])]),
                ]),
                .paragraph("Son."),
            ]
        )
    }

    func testTaskLists() {
        XCTAssertEqual(
            markdownBlocks("- [ ] süt al\n- [x] faturayı öde\n* [X] bitti\n- [ ]\n- [y] değil\n- [ ]bitişik"),
            [
                .task(done: false, text: "süt al", indent: 0),
                .task(done: true, text: "faturayı öde", indent: 0),
                .task(done: true, text: "bitti", indent: 0),
                .task(done: false, text: "", indent: 0),
                .bullet(text: "[y] değil", indent: 0),
                .bullet(text: "[ ]bitişik", indent: 0),
            ]
        )
    }

    func testNestedAndMixedLists() {
        XCTAssertEqual(
            markdownBlocks("1. Hazırlık\n    - kahve\n        - [x] çekirdek\n    - su\n2. Demleme\n\t+ sekmeli"),
            [
                .numbered(number: 1, text: "Hazırlık", indent: 0),
                .bullet(text: "kahve", indent: 1),
                .task(done: true, text: "çekirdek", indent: 2),
                .bullet(text: "su", indent: 1),
                .numbered(number: 2, text: "Demleme", indent: 0),
                .bullet(text: "sekmeli", indent: 1),
            ]
        )
    }

    // MARK: - Headings and code

    func testHeadingsOneToSix() {
        let levels = (1...6).map { String(repeating: "#", count: $0) + " Başlık \($0)" }
        XCTAssertEqual(
            markdownBlocks(levels.joined(separator: "\n")),
            (1...6).map { .heading(level: $0, text: "Başlık \($0)") }
        )
        XCTAssertEqual(markdownBlocks("## Kapanışlı ##"), [.heading(level: 2, text: "Kapanışlı")])
        XCTAssertEqual(markdownBlocks("####### yedi\n#etiket\n#"), [.paragraph("####### yedi\n#etiket\n#")])
    }

    func testFencedCodeWithLanguageTags() {
        XCTAssertEqual(
            markdownBlocks("~~~python\nprint(1)\n```\n~~~\n````md\n```\nyalın\n```\n````\n  ```\n  girintili\n  ```"),
            [
                .code(language: "python", text: "print(1)\n```"),
                .code(language: "md", text: "```\nyalın\n```"),
                .code(language: nil, text: "girintili"),
            ]
        )
        XCTAssertEqual(markdownBlocks("```satır içi``` kod"), [.paragraph("```satır içi``` kod")])
    }

    // MARK: - Inline

    func testInlineCodeBoldItalicAndStrikethrough() {
        let styled = styledInline("**kalın** *eğik* ~~eski~~ `kod`", style: style)
        let intents = styled.runs.compactMap(\.inlinePresentationIntent)
        XCTAssertEqual(String(styled.characters), "kalın eğik eski kod")
        XCTAssertTrue(intents.contains { $0.contains(.stronglyEmphasized) })
        XCTAssertTrue(intents.contains { $0.contains(.emphasized) })
        XCTAssertTrue(intents.contains { $0.contains(.strikethrough) })
        XCTAssertTrue(intents.contains { $0.contains(.code) })
    }

    func testLinksAutolinksAndImagesAreTappableLinks() {
        let styled = styledInline(
            "[belge](https://example.com/a) <https://max.dev/b> https://apple.com/c ![logo](https://x.com/l.png)",
            style: style
        )
        XCTAssertEqual(
            styled.runs.compactMap(\.link).map(\.absoluteString),
            ["https://example.com/a", "https://max.dev/b", "https://apple.com/c", "https://x.com/l.png"]
        )
        XCTAssertTrue(styled.runs.allSatisfy { $0.imageURL == nil })
        XCTAssertTrue(String(styled.characters).hasSuffix("logo"))
    }

    func testHardLineBreaks() {
        XCTAssertEqual(markdownBlocks("bir  \niki\\\nüç"), [.paragraph("bir\niki\\\nüç")])
        XCTAssertEqual(plain("bir\niki\\\nüç"), "bir\niki\nüç")
    }

    func testEscapedCharactersStayLiteral() {
        let text = "\\# başlık değil\n\\- madde değil\n\\*yıldız\\* ve 1\\. sıra"
        XCTAssertEqual(markdownBlocks(text), [.paragraph(text)])
        XCTAssertEqual(plain(text), "# başlık değil\n- madde değil\n*yıldız* ve 1. sıra")
    }

    func testHTMLStaysText() {
        let text = "<div>kutu</div> ve <b>kalın</b> &amp;"
        XCTAssertEqual(markdownBlocks(text), [.paragraph(text)])
        XCTAssertEqual(plain(text), "<div>kutu</div> ve <b>kalın</b> &")
    }

    // MARK: - Robustness

    func testMalformedInputDegradesToText() {
        let inputs = [
            "", "|", "||", "|-|", "| a |\n|---|", "|:|\n|:|", "```", "~~~~", "> ", ">", "- ", "- [",
            "**", "[a](", "![", "<", "\\", "#", "1.", "\u{0}\u{FFFF}", "\r\n\r\n", "\t\t- x",
            String(repeating: ">", count: 10_000) + " derin",
            String(repeating: "|", count: 5_000) + "\n" + String(repeating: "-|", count: 5_000),
            String(repeating: "- ", count: 2_000) + "x",
            String(repeating: "    - x\n", count: 500),
        ]
        for input in inputs {
            let rows = styledMarkdownRows(input, style: style)
            XCTAssertLessThanOrEqual(quoteDepth(markdownBlocks(input)), markdownMaxQuoteDepth)
            _ = markdownSpokenText(markdownBlocks(input), words: words)
            XCTAssertGreaterThanOrEqual(rows.count, 0)
        }
        XCTAssertEqual(markdownBlocks("\r\nbir\r\niki"), [.paragraph("bir\niki")])
    }

    private func quoteDepth(_ blocks: [MarkdownBlock]) -> Int {
        blocks.map { block in
            if case .quote(let inner) = block { return 1 + quoteDepth(inner) }
            return 0
        }.max() ?? 0
    }
}
