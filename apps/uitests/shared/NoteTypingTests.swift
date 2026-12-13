import XCTest

/// Cases for `NoteTyping.step` (task 487). No app and no Simulator are
/// needed, and no data directory: both chat phases run the whole suite of
/// their target, so these run there as well.
final class NoteTypingTests: XCTestCase {

    private let note = "E2E report 3A4F9F48"

    /// The note read twice in a row.
    func testTheNoteReadTwiceIsDone() {
        XCTAssertEqual(NoteTyping.step(note: note, before: note, now: note), .done)
    }

    /// One read of the note is not enough, whether it is the first read
    /// or the field has just caught up.
    func testTheNoteOnOneReadWaits() {
        XCTAssertEqual(NoteTyping.step(note: note, before: nil, now: note), .wait)
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "E2E ", now: note), .wait,
            "a field that just caught up is read once more"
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

    /// A stable value that does not start the note: clear it. The second
    /// case is the run that failed.
    func testAStableValueThatIsNotAPrefixIsCleared() {
        XCTAssertEqual(
            NoteTyping.step(note: note, before: "report 3A", now: "report 3A"),
            .clear(held: "report 3A")
        )
        let doubled = note + "report 3A4F9F48"
        XCTAssertEqual(
            NoteTyping.step(note: note, before: doubled, now: doubled),
            .clear(held: doubled)
        )
    }

    /// The reads of a correction that landed on top of late characters:
    /// the field passes through exactly the note, then holds it followed
    /// by its own tail. The note seen once is not taken; the doubled value
    /// seen twice is cleared.
    func testACorrectionOnTopOfLateCharactersIsNotTakenForTheNote() {
        let doubled = note + "report 3A4F9F48"
        XCTAssertEqual(NoteTyping.step(note: note, before: nil, now: note), .wait)
        XCTAssertEqual(NoteTyping.step(note: note, before: note, now: doubled), .wait)
        XCTAssertEqual(
            NoteTyping.step(note: note, before: doubled, now: doubled),
            .clear(held: doubled)
        )
    }
}
