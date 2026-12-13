import Foundation

/// What the note helper does after reading the note field back (task 487):
/// the field may hold the whole note, still be filling, hold the start of
/// the note, or hold something else entirely.
///
/// `typeText` reports success even when the Simulator took only part of the
/// text, and the rest can arrive late: run 49004011081 lost the tail of a
/// note, and run 49036206832 read the field eight seconds after the type
/// event, saw its first four characters, typed the other 43 again, and the
/// first typing's late characters arrived on top. Two reads are compared,
/// so a field that is still changing is never typed into.
enum NoteTypingStep: Equatable {
    /// The field holds the note.
    case done
    /// The field changed since the last read, or there was no last read:
    /// read it again before typing anything.
    case wait
    /// The field held `held` twice in a row and `held` starts the note:
    /// type `rest`, the part it is missing.
    case typeRest(_ rest: String)
    /// The field held `held` twice in a row and `held` does not start the
    /// note: clear it and type the whole note once more.
    case retype(held: String)
}

/// The decision `typeNote` makes. Pure: no element and no clock, so the
/// cases in `NoteTypingTests` need no app and no Simulator.
enum NoteTyping {

    /// The step for a field read as `now` after the read `before` (`nil`
    /// for the first read after typing).
    static func step(note: String, before: String?, now: String) -> NoteTypingStep {
        if now == note { return .done }
        if before != now { return .wait }
        if note.hasPrefix(now) { return .typeRest(String(note.dropFirst(now.count))) }
        return .retype(held: now)
    }
}
