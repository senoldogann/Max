import XCTest
@testable import MaxKit

/// The menu bar's status for one opening of the menu, and what a late
/// poll or stop may still write.
final class MenuBarStateTests: XCTestCase {

    private let run = ActiveRun(
        id: "run-1", conversationID: "conversation-1", scheduleID: nil,
        createdAt: "2026-12-10T09:00:00Z"
    )

    func testThePollMapsToTheStatus() {
        XCTAssertEqual(menuBarStatus(poll: .unknown), .unknown)
        XCTAssertEqual(menuBarStatus(poll: .notRunning), .notRunning)
        XCTAssertEqual(menuBarStatus(poll: .reachable([])), .idle)
        XCTAssertEqual(menuBarStatus(poll: .reachable([run])), .working(count: 1))
    }

    func testAPollFromTheCurrentOpeningIsKept() {
        var state = MenuBarState()
        state.record(.reachable([run]), from: state.opening)
        XCTAssertEqual(state.status, .working(count: 1))
    }

    /// The menu closes while a stop and its refresh are in flight: their
    /// results arrive after `forget` and must leave the glyph neutral.
    func testAStopThatEndsAfterTheMenuClosedWritesNothing() {
        var state = MenuBarState()
        state.record(.reachable([run]), from: state.opening)
        let stopOpening = state.opening

        state.forget()
        state.recordStopResult("Stopped 1 tasks.", from: stopOpening)
        state.record(.reachable([]), from: stopOpening)

        XCTAssertEqual(state.status, .unknown)
        XCTAssertNil(state.resultText)
    }

    func testAPollFromTheNextOpeningIsKept() {
        var state = MenuBarState()
        state.forget()
        state.record(.notRunning, from: state.opening)
        XCTAssertEqual(state.status, .notRunning)
    }
}
