import XCTest
@testable import MaxKitCore

/// The menu bar panel's stop note: a stop that ends after a close and reopen
/// shows its result, a poll app-wide is not involved, and nothing is written
/// while the panel is closed (task 492, item 2; main moved the poll to the
/// app-wide `MaxStatusPoller` in task 584).
final class MenuBarPanelStateTests: XCTestCase {

    func testNothingIsWrittenWhileThePanelIsClosed() {
        var panel = MenuBarPanelState()
        panel.open()
        panel.beginStop()
        panel.close()

        panel.recordStopResult("Stopped 2 tasks.")

        XCTAssertNil(panel.resultText)
        XCTAssertFalse(panel.isOpen)
    }

    /// The owner presses Stop, closes the panel and opens it again while the
    /// stop still runs: the result is for the panel open now, not for the
    /// opening the stop started in.
    func testAStopThatEndsAfterACloseAndReopenShowsItsResult() {
        var panel = MenuBarPanelState()
        panel.open()
        panel.beginStop()

        panel.close()
        panel.open()

        panel.recordStopResult("Stopped 1 tasks.")
        XCTAssertTrue(panel.isOpen)
        XCTAssertEqual(panel.resultText, "Stopped 1 tasks.")
    }

    /// A failed stop keeps its message after a reopen too: the loss mattered
    /// most when the stop failed.
    func testAFailedStopAfterAReopenShowsItsError() {
        var panel = MenuBarPanelState()
        panel.open()
        panel.beginStop()

        panel.close()
        panel.open()

        panel.recordStopResult("no connection")
        XCTAssertEqual(panel.resultText, "no connection")
    }

    /// A stop that ends after the panel closed writes nothing, and the next
    /// open starts empty instead of greeting the owner with an old result.
    func testAStopThatEndsAfterACloseDoesNotGreetTheNextOpen() {
        var panel = MenuBarPanelState()
        panel.open()
        panel.beginStop()
        panel.close()

        panel.recordStopResult("Stopped 1 tasks.")
        panel.open()

        XCTAssertNil(panel.resultText)
    }

    /// A new stop clears the old stop's note while the panel shows it.
    func testANewStopClearsTheOldNote() {
        var panel = MenuBarPanelState()
        panel.open()
        panel.recordStopResult("Stopped 1 tasks.")

        panel.beginStop()

        XCTAssertNil(panel.resultText)
    }
}
