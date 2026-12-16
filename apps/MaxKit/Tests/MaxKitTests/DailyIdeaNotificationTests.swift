import XCTest
@testable import MaxKit

final class DailyIdeaNotificationTests: XCTestCase {
    /// Task 211: a generic push has no conversation ID, actions or text to parse.
    func testDailyIdeasTapOpensIdeasWithoutAConversation() {
        let kind = pushKind(userInfo: ["kind": "daily_ideas"])
        XCTAssertEqual(kind, .dailyIdeas)
        XCTAssertEqual(kind.map(pushDestination(for:)), .ideas)
        // Task 884: quiet while the owner is in the app, a banner
        // in the background as before.
        XCTAssertEqual(
            pushPresentation(kind: kind, appInForeground: true, openConversationID: "c1"),
            .quiet
        )
        XCTAssertEqual(
            pushPresentation(kind: kind, appInForeground: false, openConversationID: "c1"),
            .banner
        )
        XCTAssertNil(pushKind(userInfo: ["kind": "future_announcement"]))
    }

    /// The switch reflects the engine and does not change until the write succeeds.
    @MainActor
    func testLoadsAndSavesTheEngineValue() async {
        var saved = [Bool]()
        let session = DailyIdeaNotificationSession(
            fetch: { false }, write: { saved.append($0) }
        )
        await session.setEnabled(true)
        XCTAssertTrue(saved.isEmpty)
        await session.load()
        XCTAssertEqual(session.phase, .available(false))
        await session.setEnabled(true)
        XCTAssertEqual(saved, [true])
        XCTAssertEqual(session.phase, .available(true))
        await session.setEnabled(true)
        XCTAssertEqual(saved, [true])
    }

    /// Missing data is not an off value, and a failed PUT must not show a false success.
    @MainActor
    func testMissingAndUncertainValuesDoNotOfferAWrite() async {
        let unavailable = DailyIdeaNotificationSession(
            fetch: { nil }, write: { _ in XCTFail("No setting was loaded") }
        )
        await unavailable.load()
        XCTAssertEqual(unavailable.phase, .unavailable)
        await unavailable.setEnabled(true)

        let failure = DailyIdeaNotificationSession(
            fetch: { true }, write: { _ in throw Offline() }
        )
        await failure.load()
        await failure.setEnabled(false)
        XCTAssertEqual(failure.phase, .failed)
        await failure.load()
        XCTAssertEqual(failure.phase, .available(true))
    }

    private struct Offline: Error {}
}
