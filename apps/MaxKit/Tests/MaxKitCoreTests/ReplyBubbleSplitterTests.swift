import XCTest
@testable import MaxKitCore

/// Only a reply longer than one screen splits (task 575, owner correction
/// 2026-12-14): the split is display only, at paragraph boundaries, never
/// inside a table, code block, list or quote, and each part fits the
/// one-screen character budget where the blocks allow.
final class ReplyBubbleSplitterTests: XCTestCase {

    private func paragraph(_ words: Int, _ word: String = "word") -> String {
        Array(repeating: word, count: words).joined(separator: " ")
    }

    /// The iPhone budget the screen computes is about one screen of text;
    /// the Mac's 720 pt column holds about twice that.
    func testCharacterBudgetIsAboutOneScreen() {
        let iPhone = ReplyBubbleSplitter.characterBudget(
            visibleHeight: 612, bubbleWidth: 286, lineHeight: 22, averageGlyphWidth: 9.24)
        XCTAssertTrue((550...650).contains(iPhone), "iPhone budget \(iPhone)")
        let mac = ReplyBubbleSplitter.characterBudget(
            visibleHeight: 400, bubbleWidth: 488, lineHeight: 16, averageGlyphWidth: 7)
        XCTAssertTrue((1100...1300).contains(mac), "Mac budget \(mac)")
        // Bigger text or a shorter screen fits fewer characters.
        let biggerText = ReplyBubbleSplitter.characterBudget(
            visibleHeight: 612, bubbleWidth: 286, lineHeight: 30, averageGlyphWidth: 12.6)
        XCTAssertLessThan(biggerText, iPhone)
        XCTAssertEqual(
            ReplyBubbleSplitter.characterBudget(
                visibleHeight: 0, bubbleWidth: 286, lineHeight: 22, averageGlyphWidth: 9),
            600)
    }

    /// A normal reply never splits, however many paragraphs it has: a
    /// three-paragraph, 300-character reply is one bubble on the iPhone
    /// budget.
    func testReplyThatFitsOneScreenStaysOneBubble() {
        let text = [paragraph(20, "alpha"), paragraph(20, "beta"), paragraph(20, "gamma")]
            .joined(separator: "\n\n")
        XCTAssertLessThan(text.count, 400)
        XCTAssertEqual(ReplyBubbleSplitter.split(text, budget: 600), [text])
        XCTAssertEqual(ReplyBubbleSplitter.split("Done.", budget: 600), ["Done."])
    }

    /// An 1,800-character reply on the iPhone budget arrives as two or
    /// three parts, each within the budget.
    func testVeryLongReplySplitsIntoPartsWithinBudget() {
        let text = [
            String(repeating: "a", count: 600),
            String(repeating: "b", count: 600),
            String(repeating: "c", count: 600),
        ].joined(separator: "\n\n")
        let parts = ReplyBubbleSplitter.split(text, budget: 600)
        XCTAssertTrue((2...3).contains(parts.count), "parts \(parts.count)")
        XCTAssertTrue(parts.allSatisfy { $0.count <= 600 }, "part lengths \(parts.map(\.count))")
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testSingleLongParagraphStaysOneBubble() {
        let text = paragraph(300)
        XCTAssertGreaterThan(text.count, 600)
        XCTAssertEqual(ReplyBubbleSplitter.split(text, budget: 600), [text])
    }

    func testManyParagraphsBecomeAtMostThreeBubbles() {
        let text = (0..<12).map { paragraph(60, "p\($0)") }.joined(separator: "\n\n")
        XCTAssertGreaterThan(text.count, 1800)
        let parts = ReplyBubbleSplitter.split(text, budget: 600)
        XCTAssertEqual(parts.count, 3)
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    /// No short-paragraph merge rule: a short paragraph inside a long
    /// reply simply rides in the part it falls in.
    func testShortParagraphRidesInItsPart() {
        let text = [paragraph(50, "alpha"), "Short.", paragraph(50, "beta")]
            .joined(separator: "\n\n")
        let parts = ReplyBubbleSplitter.split(text, budget: 300)
        XCTAssertEqual(parts.count, 2)
        XCTAssertTrue(parts.contains { $0.contains("Short.") })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testCodeFenceNeverSplitsInside() {
        let code = "```swift\n" + (0..<10).map { "let value\($0) = \($0)" }
            .joined(separator: "\n\n") + "\n```"
        let text = "\(paragraph(60, "alpha"))\n\n\(code)\n\n\(paragraph(60, "beta"))"
        let parts = ReplyBubbleSplitter.split(text, budget: 300)
        XCTAssertTrue(parts.contains { $0.contains(code) })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testTableNeverSplitsInside() {
        let table = "| Name | Value |\n| --- | --- |\n"
            + (0..<6).map { "| row\($0) | some longer cell text \($0) |" }
            .joined(separator: "\n")
        let text = "\(paragraph(60, "alpha"))\n\n\(table)\n\n\(paragraph(60, "beta"))"
        let parts = ReplyBubbleSplitter.split(text, budget: 300)
        XCTAssertTrue(parts.contains { $0.contains(table) })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testLooseListNeverSplitsInside() {
        let list = (0..<5).map { "- item \($0) with a little more text" }
            .joined(separator: "\n\n")
        let text = "\(paragraph(60, "alpha"))\n\n\(list)\n\n\(paragraph(60, "beta"))"
        let parts = ReplyBubbleSplitter.split(text, budget: 300)
        XCTAssertTrue(parts.contains { $0.contains(list) })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testQuoteNeverSplitsInside() {
        let quote = "> \(paragraph(40, "quoted"))\n>\n> \(paragraph(40, "more"))"
        let text = "\(paragraph(60, "alpha"))\n\n\(quote)\n\n\(paragraph(60, "beta"))"
        let parts = ReplyBubbleSplitter.split(text, budget: 300)
        XCTAssertTrue(parts.contains { $0.contains(quote) })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testRevealDelayIsOneToOneAndAHalfSeconds() {
        XCTAssertEqual(
            ReplyBubbleSplitter.revealDelay(forPartOfLength: 0), .milliseconds(1000))
        XCTAssertEqual(
            ReplyBubbleSplitter.revealDelay(forPartOfLength: 100_000), .milliseconds(1500))
        let middle = ReplyBubbleSplitter.revealDelay(forPartOfLength: 600)
        XCTAssertTrue(middle > .milliseconds(1000) && middle < .milliseconds(1500))
    }
}
