import XCTest

/// Mac problem-report flow (task 170) against a real local maxd:
/// Help → Report a Problem…, type a note, Send, and the test maxd
/// stores it. The note is typed through the shared
/// `NoteTyping.typeNote` helper and the stored note is asserted
/// through the shared `ReportStore` helper, the same ones the
/// iPhone report test uses. Runs in the shared chat phase: the note
/// is unique per run, so no phase of its own is needed. See
/// `apps/uitests/README.md`.
final class MaxMacReportUITests: XCTestCase {

    /// What macOS exposes as a menu item's identifier: its action selector,
    /// never the SwiftUI `.accessibilityIdentifier` (CI run 48937101004).
    /// Help is the menu bar item holding AppKit's standard `showHelp:`, and
    /// "Report a Problem…" (`ReportProblemMenuItem`) is the one SwiftUI
    /// command in it, `menuAction:`.
    private static let showHelpAction = "showHelp:"
    private static let commandAction = "menuAction:"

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

        // The report snapshots the shown inspector segment, not the chat behind it.
        app.typeKey("i", modifierFlags: .command)
        let approvals = app.buttons["inspector-segment-approvals"].firstMatch
        XCTAssertTrue(approvals.waitForExistence(timeout: 10))
        E2EHarness.activate(approvals)
        XCTAssertTrue(approvals.isSelected)

        let help = app.menuBarItems
            .containing(.menuItem, identifier: Self.showHelpAction)
            .firstMatch
        XCTAssertTrue(
            help.waitForExistence(timeout: 10),
            "no menu bar item holds '\(Self.showHelpAction)'. Accessibility tree:\n\(app.debugDescription)"
        )
        // Exactly one: a second custom Help item must fail here, not get
        // clicked in place of the report item.
        let commands = help.menuItems.matching(identifier: Self.commandAction)
        XCTAssertEqual(
            commands.count, 1,
            "Help should hold exactly one custom item, Report a Problem…. "
                + "Accessibility tree:\n\(help.debugDescription)"
        )
        E2EHarness.activate(help)
        let item = commands.firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 10), "the Help menu did not open")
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
        app.typeKey("n", modifierFlags: .command)
        XCTAssertEqual(app.windows.count, 2, "Command-N added a window while the report was key")
        XCTAssertTrue(noteField.exists, "Command-N dismissed the report")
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

        try await ReportStore.awaitStoredNote(
            note, dataDirectory: dataDirectory, timeout: 20, screen: "inspector.approvals"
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
