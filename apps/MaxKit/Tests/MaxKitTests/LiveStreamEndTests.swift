import Foundation
import XCTest
@testable import MaxKit

/// What the end of a stream means for the live view: only the current
/// stream's end counts, and a stale task never marks a new stream ended.
final class LiveStreamEndTests: XCTestCase {

    func testACleanEndOfTheCurrentStreamMarksItEndedWithoutAnError() throws {
        let outcome = try XCTUnwrap(
            liveStreamEnd(state: LiveBrowserStreamState(), generation: 2, current: 2, errorMessage: nil)
        )
        XCTAssertEqual(outcome.state.display, .ended(error: nil))
        XCTAssertNil(outcome.errorMessage)
    }

    func testAnErrorEndMarksItEndedAndKeepsTheText() throws {
        var live = LiveBrowserStreamState()
        live.apply(.browserIdle(true))
        let outcome = try XCTUnwrap(
            liveStreamEnd(state: live, generation: 3, current: 3, errorMessage: "The live view failed.")
        )
        XCTAssertEqual(outcome.state.display, .ended(error: "The live view failed."))
        XCTAssertEqual(outcome.errorMessage, "The live view failed.")
    }

    func testAStaleEndIsDroppedSoItNeverEndsTheNewStream() {
        XCTAssertNil(
            liveStreamEnd(state: LiveBrowserStreamState(), generation: 1, current: 2, errorMessage: nil)
        )
        XCTAssertNil(
            liveStreamEnd(state: LiveBrowserStreamState(), generation: 1, current: 2, errorMessage: "late")
        )
    }

    func testAFreshStreamStateIsNotEnded() throws {
        let ended = try XCTUnwrap(
            liveStreamEnd(state: LiveBrowserStreamState(), generation: 1, current: 1, errorMessage: nil)
        )
        XCTAssertEqual(ended.state.display, .ended(error: nil))
        // A retry starts from a new state, not from the ended one.
        XCTAssertEqual(LiveBrowserStreamState().display, .waiting)
    }
}
