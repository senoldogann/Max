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
    /// note followed by its own tail. So nothing is decided on one read:
    /// the field is read until two reads in a row agree (`settledStep`).
    /// Only then is it taken as holding the note, given the characters the
    /// Simulator dropped, or cleared when it holds something that is not
    /// the note's start. A field that still differs when the corrections
    /// are used up, or never stops changing, fails here with what it holds.
    @MainActor
    private func typeNote(_ note: String, into field: XCUIElement) {
        field.typeText(note)
        var firstRead = awaitNote(note, in: field)
        var correctionsLeft = Self.corrections
        while true {
            switch settledStep(for: note, in: field, from: firstRead) {
            case .done:
                return
            case .typeRest(let rest) where correctionsLeft > 0:
                correctionsLeft -= 1
                field.typeText(rest)
                firstRead = awaitNote(note, in: field)
            case .clear(let held) where correctionsLeft > 0:
                correctionsLeft -= 1
                clear(field, holding: held)
                firstRead = settledValue(of: field)
            case .wait, .typeRest, .clear:
                // Still changing after every read, or no correction left.
                let held = field.value as? String ?? ""
                XCTFail("typed the note '\(note)' but the field holds '\(held)'")
                return
            }
        }
    }

    /// What the field needs, starting from the read `firstRead`: it is
    /// read again until two reads in a row agree. `.wait` comes back only
    /// when no two of `settleReads` more reads agreed.
    @MainActor
    private func settledStep(
        for note: String, in field: XCUIElement, from firstRead: String
    ) -> NoteTypingStep {
        var before: String? = nil
        var now = firstRead
        for _ in 0..<Self.settleReads {
            let step = NoteTyping.step(note: note, before: before, now: now)
            if step != .wait { return step }
            before = now
            now = settledValue(of: field)
        }
        return NoteTyping.step(note: note, before: before, now: now)
    }

    /// What the field holds once it holds `note`, or after
    /// `completionTimeout` without that: the first read after a typing.
    @MainActor
    private func awaitNote(_ note: String, in field: XCUIElement) -> String {
        let complete = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == %@", note), object: field
        )
        _ = XCTWaiter.wait(for: [complete], timeout: Self.completionTimeout)
        return field.value as? String ?? ""
    }

    /// The field's value one settle window later: the wait ends at once
    /// when the value changes, and after `settleTimeout` when it does not.
    @MainActor
    private func settledValue(of field: XCUIElement) -> String {
        let seen = field.value as? String ?? ""
        let changed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value != %@", seen), object: field
        )
        _ = XCTWaiter.wait(for: [changed], timeout: Self.settleTimeout)
        return field.value as? String ?? ""
    }

    /// Deletes as many characters as the field was read to hold. What is
    /// left afterwards (late characters that landed meanwhile) is for the
    /// next reads to judge.
    @MainActor
    private func clear(_ field: XCUIElement, holding held: String) {
        guard !held.isEmpty else { return }
        let deletes = String(repeating: XCUIKeyboardKey.delete.rawValue, count: held.count)
        field.typeText(deletes)
    }

    /// How long the whole note gets after a typing before anything is
    /// typed on top of it. The wait ends as soon as the field holds the
    /// note, so only a late note pays for it. The run that failed had
    /// delivered four characters after eight seconds; a typing that
    /// stalls for longer than this is corrected into, and its late
    /// characters then double the note.
    private static let completionTimeout: TimeInterval = 30

    /// How long the field's value must stay the same for two reads to
    /// agree.
    private static let settleTimeout: TimeInterval = 2

    /// How many more reads `settledStep` takes to find two that agree. A
    /// read ends early when the value changes, so a field that keeps
    /// changing uses them up in less than `settleReads` windows.
    private static let settleReads = 5

    /// How many times `typeNote` corrects the field after the first
    /// typing: each typing of what is missing and each clearing is one.
    private static let corrections = 3
}
