import XCTest

/// Cases for `NoteTyping.step` (task 487). No app and no Simulator are
/// needed, and no data directory: both chat phases run the whole suite of
/// their target, so these run there as well.
final class NoteTypingTests: XCTestCase {

    private let note = "E2E report 3A4F9F48"

    /// The whole note, which is also what a field that caught up late
    /// holds when the late characters have all arrived.
    func testAFieldThatHoldsTheNoteIsDone() {
        XCTAssertEqual(NoteTyping.step(note: note, before: nil, now: note), .done)
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "E2E ", now: note), .done,
            "a field that just caught up late is done"
        )
    }

    /// A value read twice in a row that starts the note: type the rest.
    func testAStablePrefixTypesWhatIsMissing() {
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "E2E ", now: "E2E "),
            .typeRest("report 3A4F9F48")
        )
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "", now: ""), .typeRest(note),
            "an empty stable field gets the whole note"
        )
    }

    /// A value that moved between the reads: wait, type nothing.
    func testAValueStillChangingWaits() {
        XCTAssertEqual(NoteTyping.step(note: note, before: nil, now: "E2E "), .wait)
        XCTAssertEqual(NoteTyping.step(note: note, before: "E2E ", now: "E2E r"), .wait)
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "E2E report", now: "E2E report 3A4"),
            .wait, "the late tail of the first typing is still arriving"
        )
    }

    /// A stable value that does not start the note: clear it and type the
    /// whole note again. The second case is the run that failed.
    func testAValueThatIsNotAPrefixIsTypedAgain() {
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "report 3A", now: "report 3A"),
            .retype(held: "report 3A")
        )
        let doubled = note + "report 3A4F9F48"
        XCTAssertEqual(
            NoteTyping.step(note: note, before: doubled, now: doubled),
            .retype(held: doubled)
        )
    }
}
