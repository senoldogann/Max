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
}
