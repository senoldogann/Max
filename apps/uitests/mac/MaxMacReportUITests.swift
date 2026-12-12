import XCTest

/// Mac problem-report flow (task 170) against a real local maxd:
/// Help → Report a Problem…, type a note, Send, and the test maxd
/// stores it. The stored note is asserted through the shared
/// `ReportStore` helper, the same one the iPhone report test uses.
/// Runs in the shared chat phase: the note is unique per run, so
/// no phase of its own is needed. See `apps/uitests/README.md`.
final class MaxMacReportUITests: XCTestCase {

    /// The Help menu's "Report a Problem…" item (`ReportProblemMenuItem`).
    private static let reportItem = "help-report-problem"

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testReportFromHelpMenuReachesMaxd() async throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )

        // The Help menu bar item has no identifier of its own: it is the
        // one whose menu holds the report item.
        let help = app.menuBarItems
            .containing(.menuItem, identifier: Self.reportItem)
            .firstMatch
        XCTAssertTrue(
            help.waitForExistence(timeout: 10),
            "no menu bar item holds '\(Self.reportItem)'. Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(help)
        let item = app.menuItems[Self.reportItem].firstMatch
        XCTAssertTrue(
            item.waitForExistence(timeout: 10),
            "Help has no '\(Self.reportItem)' item. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(item)

        let noteField = app.descendants(matching: .any)["report-note-field"]
            .firstMatch
        XCTAssertTrue(
            noteField.waitForExistence(timeout: 10),
            "the report window did not open. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        let note = "E2E report \(UUID().uuidString)"
        E2EHarness.activate(noteField)
        noteField.typeText(note)

        let send = app.descendants(matching: .any)["report-send-button"]
            .firstMatch
        XCTAssertTrue(send.waitForExistence(timeout: 5), "no Send button")
        let enabled = NSPredicate(format: "isEnabled == true")
        let ready = XCTNSPredicateExpectation(predicate: enabled, object: send)
        XCTAssertEqual(
            XCTWaiter.wait(for: [ready], timeout: 10), .completed,
            "Send stayed disabled after typing the note"
        )
        E2EHarness.activate(send)

        try await ReportStore.awaitStoredNote(
            note, dataDirectory: dataDirectory, timeout: 20
        )
        let closed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: noteField
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [closed], timeout: 10), .completed,
            "the report window stayed open after Send"
        )
    }
}
