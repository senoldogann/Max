import XCTest

/// iOS problem-report flow (task 171) against a real local maxd:
/// Settings → Report a problem, type a note, Send, and the test
/// maxd stores it. The Settings row is the entry because XCUITest
/// cannot shake the phone; the note is typed through the shared
/// `NoteTyping.typeNote` helper and the stored note is asserted
/// through the shared `ReportStore` helper, the same ones the Mac
/// report test uses. Runs in the shared chat phase: the note is
/// unique per run, so no phase of its own is needed. See
/// `apps/uitests/README.md`.
final class MaxIOSReportUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testOpeningDiagnosticsDoesNotPresentSaveOrShare() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(E2EHarness.composer(in: app).waitForExistence(timeout: 20))
        try E2EHarness.openSettingsFromDrawer(in: app)
        let report = app.descendants(matching: .any)["settings-row-report-problem"].firstMatch
        XCTAssertTrue(report.waitForExistence(timeout: 10))
        E2EHarness.activate(report)
        let export = app.buttons["report-export-diagnostics"].firstMatch
        XCTAssertTrue(export.waitForExistence(timeout: 10))
        E2EHarness.activate(export)
        XCTAssertTrue(app.buttons["diagnostics-close"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["diagnostics-save"].exists)
        XCTAssertFalse(app.buttons["diagnostics-share"].exists)
        E2EHarness.activate(app.buttons["diagnostics-close"])
        let note = app.descendants(matching: .any)["report-note-field"].firstMatch
        XCTAssertTrue(note.waitForExistence(timeout: 10))
    }

    @MainActor
    func testReportFromSettingsReachesMaxd() async throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        try E2EHarness.openSettingsFromDrawer(in: app)

        let row = app.descendants(matching: .any)["settings-row-report-problem"]
            .firstMatch
        XCTAssertTrue(
            row.waitForExistence(timeout: 10),
            "Settings has no Report a problem row. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        E2EHarness.activate(row)

        let noteField = app.descendants(matching: .any)["report-note-field"]
            .firstMatch
        XCTAssertTrue(
            noteField.waitForExistence(timeout: 10),
            "the report sheet did not open. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )
        let note = "E2E report \(UUID().uuidString)"
        E2EHarness.activate(noteField)
        NoteTyping.typeNote(note, into: noteField)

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

        // The sheet dismisses onto the chat; the toast is the
        // owner's confirmation that the report was sent.
        let toast = app.descendants(matching: .any)["report-toast"].firstMatch
        XCTAssertTrue(
            toast.waitForExistence(timeout: 10),
            "no confirmation toast after Send. "
                + "Accessibility tree:\n\(app.debugDescription)"
        )

        try await ReportStore.awaitStoredNote(
            note, dataDirectory: dataDirectory, timeout: 20
        )
        let dismissed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: noteField
        )
        XCTAssertEqual(
            XCTWaiter.wait(for: [dismissed], timeout: 10), .completed,
            "the report sheet stayed up after Send"
        )
    }
}
