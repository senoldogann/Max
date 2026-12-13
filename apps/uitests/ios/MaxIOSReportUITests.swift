import XCTest

/// iOS problem-report flow (task 171) against a real local maxd:
/// Settings → Report a problem, type a note, Send, and the test
/// maxd stores it. The Settings row is the entry because XCUITest
/// cannot shake the phone; the stored note is asserted through the
/// shared `ReportStore` helper, the same one the Mac report test
/// uses. Runs in the shared chat phase: the note is unique per run,
/// so no phase of its own is needed. See `apps/uitests/README.md`.
final class MaxIOSReportUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testReportFromSettingsReachesMaxd() async throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        XCTAssertTrue(
            E2EHarness.composer(in: app).waitForExistence(timeout: 20),
            "composer did not appear; is maxd running on the MAX_DATA_DIR passed?"
        )
        E2EHarness.openSettingsFromDrawer(in: app)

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
        typeNote(note, into: noteField)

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

    /// Types `note` into the empty, focused note field and returns once
    /// the field holds exactly `note`.
    ///
    /// XCUITest reports `typeText` as done even when the Simulator took
    /// only part of the text, and the rest can be late or dropped. On run
    /// 49004011081 the note reached maxd as its first character, Send was
    /// already enabled, and the test waited for a note nobody had sent. On
    /// run 49036206832 the field held "E2E " eight seconds after the type
    /// event, the helper typed the other 43 characters again, and the
    /// first typing's late characters arrived too, so the field held the
    /// note followed by its own tail. So the field is read back until two
    /// reads agree (`NoteTyping.step`), the characters the Simulator
    /// dropped are typed only then, a field that holds something that is
    /// not the note's start is cleared and typed again, and a field that
    /// still differs fails here with what it holds.
    @MainActor
    private func typeNote(_ note: String, into field: XCUIElement) {
        field.typeText(note)
        var before: String? = nil
        var justTyped = true
        for _ in 0..<Self.typingRounds {
            let now = justTyped ? awaitNote(note, in: field) : settledValue(of: field)
            justTyped = false
            switch NoteTyping.step(note: note, before: before, now: now) {
            case .done:
                return
            case .wait:
                // The field is still filling: read it again after a settle
                // window instead of typing into it.
                before = now
            case .typeRest(let rest):
                field.typeText(rest)
                before = nil
                justTyped = true
            case .retype(let held):
                clear(field, holding: held)
                field.typeText(note)
                before = nil
                justTyped = true
            }
        }
        let held = field.value as? String ?? ""
        XCTFail("typed the note '\(note)' but the field holds '\(held)'")
    }

    /// The field once it holds `note` or has stopped changing, for a read
    /// that follows a typing: the whole note gets the long bound, then the
    /// field gets `settleTimeout` to show any change.
    @MainActor
    private func awaitNote(_ note: String, in field: XCUIElement) -> String {
        let complete = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == %@", note), object: field
        )
        if XCTWaiter.wait(for: [complete], timeout: Self.completionTimeout) == .completed {
            return field.value as? String ?? ""
        }
        return settledValue(of: field)
    }

    /// The field's value after `settleTimeout` without a change. A value
    /// that changes in that window is returned as it is, so the caller
    /// sees two different reads and waits again.
    @MainActor
    private func settledValue(of field: XCUIElement) -> String {
        let seen = field.value as? String ?? ""
        let changed = XCTNSPredicateExpectation(
            predicate: NSPredicate { element, _ in
                ((element as? XCUIElement)?.value as? String ?? "") != seen
            },
            object: field
        )
        _ = XCTWaiter.wait(for: [changed], timeout: Self.settleTimeout)
        return field.value as? String ?? ""
    }

    /// Empties a field that holds something the note does not start with.
    @MainActor
    private func clear(_ field: XCUIElement, holding held: String) {
        guard !held.isEmpty else { return }
        let deletes = String(repeating: XCUIKeyboardKey.delete.rawValue, count: held.count)
        field.typeText(deletes)
    }

    /// How long the whole note gets after a typing, before the field is
    /// read back and found late or dropped.
    private static let completionTimeout: TimeInterval = 8

    /// How long the field's value must stay the same to count as settled.
    /// The CI run that failed showed a stall of several seconds between two
    /// deliveries of one typing, so this window is wide enough not to take
    /// a pause for the end of the typing.
    private static let settleTimeout: TimeInterval = 2

    /// How many steps `typeNote` takes: type the rest, or clear and retype.
    private static let typingRounds = 3
}
