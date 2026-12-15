import XCTest
@testable import MaxKitCore

/// The question an intent or a link carries: trimmed, never empty, capped.
final class MaxQuestionTests: XCTestCase {

    func testTrimsTheWhitespaceAroundTheQuestion() {
        XCTAssertEqual(MaxQuestion("  What is on my calendar?  ")?.text, "What is on my calendar?")
        XCTAssertEqual(MaxQuestion("\n\tSummarize this\n")?.text, "Summarize this")
    }

    func testKeepsInnerSpacesAndNewlines() {
        XCTAssertEqual(MaxQuestion("first line\nsecond  line")?.text, "first line\nsecond  line")
    }

    func testRefusesEmptyAndWhitespaceOnlyText() {
        XCTAssertNil(MaxQuestion(""))
        XCTAssertNil(MaxQuestion("   "))
        XCTAssertNil(MaxQuestion("\n\t\r\n"))
    }

    func testAcceptsAQuestionAtTheLengthCap() {
        let atCap = String(repeating: "a", count: MaxQuestion.maxLength)
        XCTAssertEqual(MaxQuestion(atCap)?.text.count, MaxQuestion.maxLength)

        let pastCap = String(repeating: "a", count: MaxQuestion.maxLength + 1)
        XCTAssertNil(MaxQuestion(pastCap))
    }

    /// The cap counts characters, not bytes: a Turkish question is not
    /// shorter than the same number of Latin letters.
    func testTheCapCountsCharactersNotBytes() {
        let atCap = String(repeating: "ğ", count: MaxQuestion.maxLength)
        XCTAssertNotNil(MaxQuestion(atCap))
    }

    /// The trim happens before the cap, so the cap is a cap on the question.
    func testTrimHappensBeforeTheLengthCheck() {
        let padded = "  " + String(repeating: "a", count: MaxQuestion.maxLength) + "  "
        XCTAssertNotNil(MaxQuestion(padded))
    }
}
