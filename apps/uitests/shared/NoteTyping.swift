import XCTest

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

/// The note typing helper shared by the iPhone and Mac report tests
/// (tasks 487/495): `typeNote` types the note into the field and reads
/// it back until the field holds exactly the note. `step`, the decision
/// those reads make, is pure: no element and no clock, so the cases in
/// `NoteTypingTests` need no app and no Simulator.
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

    /// Types `note` into the empty, focused note field and returns once
    /// the field holds exactly `note`.
    ///
    /// XCUITest reports `typeText` as done even when the runner took
    /// only part of the text, and the rest can be late or dropped. On iOS
    /// run 49004011081 the note reached maxd as its first character, Send
    /// was already enabled, and the test waited for a note nobody had
    /// sent. On run 49036206832 the field held "E2E " eight seconds after
    /// the type event, the helper typed the other 43 characters again, and
    /// the first typing's late characters arrived too, so the field held
    /// the note followed by its own tail. So nothing is decided on one
    /// read: the field is read until two reads in a row agree
    /// (`settledStep`). Only then is it taken as holding the note, given
    /// the characters the runner dropped, or cleared when it holds
    /// something that is not the note's start. A field that still differs
    /// when the corrections are used up, or never stops changing, fails
    /// here with what it holds -- the hint the Mac test lacked when a
    /// wrong note failed it at the stored-note check (task 495).
    @MainActor
    static func typeNote(_ note: String, into field: XCUIElement) {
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
    private static func settledStep(
        for note: String, in field: XCUIElement, from firstRead: String
    ) -> NoteTypingStep {
        var before: String? = nil
        var now = firstRead
        for _ in 0..<Self.settleReads {
            let step = step(note: note, before: before, now: now)
            if step != .wait { return step }
            before = now
            now = settledValue(of: field)
        }
        return step(note: note, before: before, now: now)
    }

    /// What the field holds once it holds `note`, or after
    /// `completionTimeout` without that: the first read after a typing.
    @MainActor
    private static func awaitNote(_ note: String, in field: XCUIElement) -> String {
        let complete = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == %@", note), object: field
        )
        _ = XCTWaiter.wait(for: [complete], timeout: Self.completionTimeout)
        return field.value as? String ?? ""
    }

    /// The field's value one settle window later: the wait ends at once
    /// when the value changes, and after `settleTimeout` when it does not.
    @MainActor
    private static func settledValue(of field: XCUIElement) -> String {
        let seen = field.value as? String ?? ""
        let changed = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value != %@", seen), object: field
        )
        _ = XCTWaiter.wait(for: [changed], timeout: Self.settleTimeout)
        return field.value as? String ?? ""
    }

    /// Takes what the field holds out of it. iOS deletes one character per
    /// character it was read to hold; macOS selects everything and deletes,
    /// the way the Mac tests replace a field's text. What is left
    /// afterwards (late characters that landed meanwhile) is for the next
    /// reads to judge.
    @MainActor
    private static func clear(_ field: XCUIElement, holding held: String) {
        guard !held.isEmpty else { return }
        #if os(macOS)
            field.typeKey("a", modifierFlags: .command)
            field.typeKey(.delete, modifierFlags: [])
        #else
            let deletes = String(repeating: XCUIKeyboardKey.delete.rawValue, count: held.count)
            field.typeText(deletes)
        #endif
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
