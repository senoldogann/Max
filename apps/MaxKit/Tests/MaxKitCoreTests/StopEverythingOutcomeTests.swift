import XCTest
@testable import MaxKitCore

/// Stop everything from the Mac rail shares the menu bar panel's typed
/// outcome (task 728, item 1, from dot's audit of main d7a237a5): a
/// missing session and a failed request used to vanish into `try?`.
final class StopEverythingOutcomeTests: XCTestCase {

    /// The dialog opened while maxd answered and the connection dropped
    /// before the owner confirmed: the attempt is unconfirmed, never a
    /// silent no-op that reads as a stop.
    func testDisconnectBetweenDialogAndConfirmIsUnconfirmed() {
        XCTAssertEqual(
            stopEverythingAttempt(hasClient: false, isStopping: false),
            .unconfirmedMissingClient
        )
    }

    func testAConnectedConfirmSends() {
        XCTAssertEqual(
            stopEverythingAttempt(hasClient: true, isStopping: false),
            .send
        )
    }

    /// A second confirm while a stop runs does not send a second
    /// request and does not claim the first one's result.
    func testAConfirmWhileStoppingIsUnconfirmed() {
        XCTAssertEqual(
            stopEverythingAttempt(hasClient: true, isStopping: true),
            .unconfirmedAlreadyStopping
        )
    }

    func testOnlyAnAnsweredStopIsConfirmed() {
        XCTAssertTrue(StopEverythingOutcome.stopped(count: 0).isConfirmed)
        XCTAssertTrue(StopEverythingOutcome.stopped(count: 2).isConfirmed)
        XCTAssertFalse(
            StopEverythingOutcome.unconfirmed(message: "no connection").isConfirmed
        )
    }
}
