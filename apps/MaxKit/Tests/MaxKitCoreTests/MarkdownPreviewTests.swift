import XCTest
@testable import MaxKitCore

final class MarkdownPreviewTests: XCTestCase {
    /// Task 899: the Mac inspector and Feed exposed reply markup.
    func testReplyWordsSurviveFormattingAndTruncation() {
        XCTAssertEqual(
            markdownPreview("Bu, yerde duran **büyük bir başlık (örnek)**."),
            "Bu, yerde duran büyük bir başlık (örnek)."
        )
        XCTAssertEqual(markdownPreview("Kısa cevap: **kime ve hangi…"), "Kısa cevap: kime ve hangi…")
        XCTAssertEqual(markdownPreview("Closed** and __open"), "Closed and open")
        XCTAssertEqual(markdownPreview("**   \t\n"), "")
    }

    func testStructuresCollapseIntoOneReadableLine() {
        let reply = """
            ## **Özet** ##
            - [x] _Bitti_
            1) [Read **more**](https://example.test/a_(b)) now
            > *Note* \t and `let x = 2 * 4`
            """
        XCTAssertEqual(markdownPreview(reply), "Özet Bitti Read more now Note and let x = 2 * 4")
        XCTAssertEqual(markdownPreview("• Hi\r\n\t+ you\n* ~~old~~"), "Hi you old")
        XCTAssertEqual(markdownPreview("![A plan](https://example.test/a…"), "A plan")
        XCTAssertEqual(markdownPreview("Here\n```swift\nlet n = 1\n```\nDone"), "Here let n = 1 Done")
    }

    /// The engine flattens and may cut a fenced reply before the closing ticks.
    func testAnAlreadyFlattenedFenceDoesNotSwallowTheWholeReply() {
        let snippet = "```swift let file = \"/tmp/file*\"…"
        XCTAssertEqual(markdownPreview(snippet), "swift let file = \"/tmp/file*\"…")
    }

    /// Review of task 899: a date, an amount or a wildcard can look like markup.
    func testAmbiguousListAndEmphasisMarkersStayLiteral() {
        for literal in [
            "12. joulukuuta", "12. 12. 2026", "39. € (vergi dahil)", "2. kat",
            "*nix *123# /tmp/file*", "**/*.swift", "_private", "/usr/local/bin/_private", "src/**",
        ] {
            XCTAssertEqual(markdownPreview(literal), literal)
        }
        XCTAssertEqual(markdownPreview("12. päivä\n13. päivä"), "12. päivä 13. päivä")
        XCTAssertEqual(markdownPreview("1. *One*\n2. _İki_"), "One İki")
    }

    /// A dunder filename or dotted identifier is not bold emphasis.
    func testDunderIdentifiersKeepTheirUnderscores() {
        let snippet = "File name __init__.py; inspect pkg.__version__ and /tmp/__init__.py."
        XCTAssertEqual(markdownPreview(snippet), snippet)
        XCTAssertEqual(markdownPreview("Read __bold__; then __more bold__."), "Read bold; then more bold.")
    }

    func testNotEverySymbolIsMarkdown() {
        let line = "#42 foo_bar_baz 2 * 3 x**2 2026. yıl https://example.test/_foo_bar"
        XCTAssertEqual(markdownPreview(line), line)
        XCTAssertEqual(markdownPreview(#"\*literal\* and `a_b`"#), "*literal* and a_b")
        let files = "Use *.swift, src/**/*.c or C# with 2 ** 3"
        XCTAssertEqual(markdownPreview(files), files)
        XCTAssertEqual(markdownPreview("*8* **https://example.test/a/**"), "8 https://example.test/a/")
        XCTAssertEqual(markdownPreview("*Italic*. **https://example.test/a_b**."), "Italic. https://example.test/a_b.")
    }
}
