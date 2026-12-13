import Foundation

/// What the note helper does after reading the note field back (task 487):
/// the field may hold the whole note, still be filling, hold the start of
/// the note, or hold something else entirely.
///
/// `typeText` reports success even when the Simulator took only part of the
/// text, and the rest can arrive late: run 49004011081 lost the tail of a
/// note, and run 49036206832 read the field eight seconds after the type
/// event, saw its first four characters, typed the other 43 again, and the
/// first typing's late characters arrived on top. Nothing is decided on one
/// read: two reads in a row must agree before the field is taken as done,
/// typed into or cleared.
enum NoteTypingStep: Equatable {
    /// The field held the note twice in a row.
    case done
    /// The field changed since the last read, or there was no last read:
    /// read it again before doing anything.
    case wait
    /// The field held `held` twice in a row and `held` starts the note:
    /// type `rest`, the part it is missing.
    case typeRest(_ rest: String)
    /// The field held `held` twice in a row and `held` does not start the
    /// note: clear it. The reads after the clear decide what to type.
    case clear(held: String)
}

/// The decision `typeNote` makes. Pure: no element and no clock, so the
/// cases in `NoteTypingTests` need no app and no Simulator.
enum NoteTyping {

    /// The step for a field read as `now` after the read `before` (`nil`
    /// for the first read after a typing or a clear).
    ///
    /// The note itself needs two reads as well: a correction typed on top
    /// of late characters passes through exactly the note on its way to a
    /// doubled one.
    static func step(note: String, before: String?, now: String) -> NoteTypingStep {
        if before != now { return .wait }
        if now == note { return .done }
        if note.hasPrefix(now) { return .typeRest(String(note.dropFirst(now.count))) }
        return .clear(held: now)
    }
}
