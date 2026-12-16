import Foundation
import XCTest

@testable import MaxKitCore

/// The quick-ask draft: what counts as a question, what the sink receives,
/// and what the length limit does to a long paste.
final class QuickAskDraftTests: XCTestCase {

    func testAnEmptyDraftCannotBeSent() {
        let draft = QuickAskDraft()
        XCTAssertFalse(draft.canSubmit)
        XCTAssertNil(draft.submission())
    }

    func testSpacesAndNewlinesAloneAreNotAQuestion() {
        let draft = QuickAskDraft(text: " \n\t\n ")
        XCTAssertFalse(draft.canSubmit)
        XCTAssertNil(draft.submission())
        XCTAssertEqual(draft.question, "")
    }

    func testTheSubmissionIsTheTextWithoutItsEdges() {
        let draft = QuickAskDraft(text: "  What is on my calendar?\n")
        XCTAssertEqual(draft.question, "What is on my calendar?")
        XCTAssertEqual(draft.submission(), QuickAskSubmission(question: "What is on my calendar?"))
    }

    func testNewlinesInsideTheQuestionStay() {
        let draft = QuickAskDraft(text: "First line\nsecond line")
        XCTAssertEqual(draft.question, "First line\nsecond line")
    }

    func testAPasteIsCutAtTheLimit() {
        let text = String(repeating: "a", count: QuickAskDraft.maxTextLength + 25)
        let draft = QuickAskDraft(text: text)
        XCTAssertEqual(draft.text.count, QuickAskDraft.maxTextLength)
        XCTAssertTrue(draft.canSubmit)
    }

    func testATextAtTheLimitIsKeptWhole() {
        let text = String(repeating: "b", count: QuickAskDraft.maxTextLength)
        XCTAssertEqual(QuickAskDraft(text: text).text, text)
    }

    /// The limit counts characters the owner sees, so it never splits one.
    func testTheLimitCountsWhatTheOwnerSees() {
        let text = String(repeating: "🙂", count: QuickAskDraft.maxTextLength + 1)
        let draft = QuickAskDraft(text: text)
        XCTAssertEqual(draft.text, String(repeating: "🙂", count: QuickAskDraft.maxTextLength))
        XCTAssertEqual(draft.text.count, QuickAskDraft.maxTextLength)
    }

    func testTypingReplacesTheTextAndKeepsTheLimit() {
        var draft = QuickAskDraft()
        draft.setText("hi")
        XCTAssertEqual(draft.text, "hi")
        draft.setText("  hi  ")
        XCTAssertEqual(draft.question, "hi")
        XCTAssertEqual(draft.submission()?.question, "hi")
    }

    func testASubmissionCarriesOnlyTheQuestion() throws {
        let submission = QuickAskSubmission(question: "Open my inbox")
        let data = try JSONEncoder().encode(submission)
        XCTAssertEqual(try JSONDecoder().decode(QuickAskSubmission.self, from: data), submission)
    }
}
