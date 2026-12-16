import XCTest
@testable import MaxKitCore

/// One load at a time, and no request lost while a load runs.
final class RefreshGateTests: XCTestCase {

    func testTheFirstAskLoadsAndALoneLoadEnds() {
        var gate = RefreshGate()
        XCTAssertTrue(gate.ask())
        XCTAssertTrue(gate.isLoading)
        XCTAssertFalse(gate.finish())
        XCTAssertFalse(gate.isLoading)
    }

    /// The owner grants a permission while an earlier read is in flight:
    /// that read may predate the grant, so one more load must follow it.
    func testARefreshAskedDuringALoadRunsAgainAfterIt() {
        var gate = RefreshGate()
        XCTAssertTrue(gate.ask())
        XCTAssertFalse(gate.ask())
        XCTAssertFalse(gate.ask())

        XCTAssertTrue(gate.finish())
        XCTAssertTrue(gate.isLoading)
        XCTAssertFalse(gate.finish())
        XCTAssertFalse(gate.isLoading)
    }

    /// The first caller's view went away while a second request waited: the
    /// request is not run in the cancelled task, and the next caller runs it.
    /// Running it there failed with the same cancellation (task 492).
    func testACancelledLoadLeavesTheWaitingRequestForTheNextCaller() {
        var gate = RefreshGate()
        XCTAssertTrue(gate.ask())
        XCTAssertFalse(gate.ask())

        gate.finishCancelled()

        XCTAssertTrue(gate.isLoading, "the waiting request is still owed")
        XCTAssertTrue(gate.ask(), "the next caller runs the waiting request")
        XCTAssertFalse(gate.finish())
        XCTAssertFalse(gate.isLoading)
    }

    /// A cancelled load with nothing waiting leaves the gate idle, so the
    /// spinner stops.
    func testACancelledLoadWithNothingWaitingGoesIdle() {
        var gate = RefreshGate()
        XCTAssertTrue(gate.ask())
        gate.finishCancelled()
        XCTAssertFalse(gate.isLoading)
        XCTAssertTrue(gate.ask())
    }
}
