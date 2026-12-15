import XCTest

/// Mac Needs you flow (task 334) against a real local maxd: the rail's first
/// entry opens the list sheet, and the sheet settles on the engine's answer —
/// rows, the empty caption, or the older-engine line — never an error.
final class MaxMacNeedsYouUITests: XCTestCase {

    private enum ID {
        static let row = "needs-you-row"
        static let sheet = "needs-you-sheet"
        static let list = "needs-you-list"
        static let empty = "needs-you-empty"
        static let unavailable = "needs-you-unavailable"
        static let error = "needs-you-error"
        static func item(_ kind: String) -> String { "needs-you-item-\(kind)" }
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testRailEntryOpensNeedsYouSheet() throws {
        let app = E2EHarness.launch(dataDirectory: try E2EHarness.requireDataDirectory())
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; the chat is the landing screen"
        )

        let row = E2EHarness.element(ID.row, in: app)
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "the rail has no Needs you entry.\n" + app.debugDescription
        )
        E2EHarness.activate(row)

        let sheet = app.descendants(matching: .any)[ID.sheet].firstMatch
        XCTAssertTrue(
            sheet.waitForExistence(timeout: 10),
            "the Needs you sheet did not open.\n" + app.debugDescription
        )
        let states = [
            ID.empty, ID.unavailable, ID.item("approval"), ID.item("question"), ID.item("blocked"),
        ].map { app.descendants(matching: .any)[$0].firstMatch }
        let settled = NSPredicate { _, _ in states.contains { $0.exists } }
        XCTAssertEqual(
            XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: settled, object: nil)], timeout: 20),
            .completed,
            "the Needs you sheet showed no list, empty state or older-engine line.\n"
                + app.debugDescription
        )
        XCTAssertFalse(
            app.descendants(matching: .any)[ID.error].firstMatch.exists,
            "the Needs you sheet showed a failure against the test maxd"
        )
    }
}
