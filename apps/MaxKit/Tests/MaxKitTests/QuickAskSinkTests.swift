import Foundation
import XCTest

@testable import MaxKit

/// The sink the Mac app starts with: the newest question waits, and taking
/// it forgets it, so the chat screen never sends one question twice.
@MainActor
final class QuickAskSinkTests: XCTestCase {

    func testTheStoreKeepsTheNewestQuestion() async {
        let store = PendingQuickAskStore()
        XCTAssertNil(store.pending)
        await store.submit(QuickAskSubmission(question: "first"))
        await store.submit(QuickAskSubmission(question: "second"))
        XCTAssertEqual(store.pending?.question, "second")
    }

    func testTakingTheQuestionForgetsIt() async {
        let store = PendingQuickAskStore()
        await store.submit(QuickAskSubmission(question: "only"))
        XCTAssertEqual(store.take()?.question, "only")
        XCTAssertNil(store.pending)
        XCTAssertNil(store.take())
    }

    func testEverySubmissionChangesTheRevisionEvenWhenTheTextRepeats() async {
        let store = PendingQuickAskStore()
        XCTAssertEqual(store.revision, 0)
        await store.submit(QuickAskSubmission(question: "same"))
        await store.submit(QuickAskSubmission(question: "same"))
        XCTAssertEqual(store.revision, 2)
        _ = store.take()
        XCTAssertEqual(store.revision, 2)
    }
}
