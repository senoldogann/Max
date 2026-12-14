import XCTest
@testable import MaxKit

/// A long reply shows as two or three bubbles (task 575): the split is
/// display only, at paragraph boundaries, never inside a table, code
/// block, list or quote, and short paragraphs merge.
final class ReplyBubbleSplitterTests: XCTestCase {

    private func paragraph(_ words: Int, _ word: String = "word") -> String {
        Array(repeating: word, count: words).joined(separator: " ")
    }

    func testShortReplyStaysOneBubble() {
        XCTAssertEqual(ReplyBubbleSplitter.split("Done."), ["Done."])
        let twoShort = "First thought here.\n\nSecond thought here."
        XCTAssertEqual(ReplyBubbleSplitter.split(twoShort), [twoShort])
    }

    func testSingleLongParagraphStaysOneBubble() {
        let text = paragraph(80)
        XCTAssertEqual(ReplyBubbleSplitter.split(text), [text])
    }

    func testTwoLongParagraphsBecomeTwoBubbles() {
        let first = paragraph(30, "alpha")
        let second = paragraph(30, "beta")
        XCTAssertEqual(ReplyBubbleSplitter.split("\(first)\n\n\(second)"), [first, second])
    }

    func testManyParagraphsBecomeAtMostThreeBubbles() {
        let text = (0..<8).map { paragraph(25, "p\($0)") }.joined(separator: "\n\n")
        let parts = ReplyBubbleSplitter.split(text)
        XCTAssertEqual(parts.count, 3)
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testShortParagraphsMergeSoNoBubbleIsAStub() {
        let text = [
            paragraph(30, "alpha"), "Short.", paragraph(30, "beta"), "Tiny.",
            paragraph(30, "gamma"),
        ].joined(separator: "\n\n")
        let parts = ReplyBubbleSplitter.split(text)
        XCTAssertTrue(parts.allSatisfy { $0.count >= ReplyBubbleSplitter.minimumBubbleCharacters })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testCodeFenceNeverSplitsInside() {
        let code = "```swift\n" + (0..<10).map { "let value\($0) = \($0)" }
            .joined(separator: "\n\n") + "\n```"
        let text = "\(paragraph(30, "alpha"))\n\n\(code)\n\n\(paragraph(30, "beta"))"
        let parts = ReplyBubbleSplitter.split(text)
        XCTAssertTrue(parts.contains { $0.contains(code) })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testTableNeverSplitsInside() {
        let table = "| Name | Value |\n| --- | --- |\n"
            + (0..<6).map { "| row\($0) | some longer cell text \($0) |" }
            .joined(separator: "\n")
        let text = "\(paragraph(30, "alpha"))\n\n\(table)\n\n\(paragraph(30, "beta"))"
        let parts = ReplyBubbleSplitter.split(text)
        XCTAssertTrue(parts.contains { $0.contains(table) })
    }

    func testLooseListNeverSplitsInside() {
        let list = (0..<5).map { "- item \($0) with a little more text" }
            .joined(separator: "\n\n")
        let text = "\(paragraph(30, "alpha"))\n\n\(list)\n\n\(paragraph(30, "beta"))"
        let parts = ReplyBubbleSplitter.split(text)
        XCTAssertTrue(parts.contains { $0.contains(list) })
        XCTAssertEqual(parts.joined(separator: "\n\n"), text)
    }

    func testQuoteNeverSplitsInside() {
        let quote = "> \(paragraph(20, "quoted"))\n>\n> \(paragraph(20, "more"))"
        let text = "\(paragraph(30, "alpha"))\n\n\(quote)\n\n\(paragraph(30, "beta"))"
        let parts = ReplyBubbleSplitter.split(text)
        XCTAssertTrue(parts.contains { $0.contains(quote) })
    }

    func testRevealDelayIsAboutASecondAndCapped() {
        XCTAssertEqual(
            ReplyBubbleSplitter.revealDelay(forPartOfLength: 0), .milliseconds(800))
        XCTAssertEqual(
            ReplyBubbleSplitter.revealDelay(forPartOfLength: 100_000), .milliseconds(1200))
        let middle = ReplyBubbleSplitter.revealDelay(forPartOfLength: 150)
        XCTAssertTrue(middle > .milliseconds(800) && middle < .milliseconds(1200))
    }
}
