import XCTest
@testable import MaxKit

/// The composer's microphone control shows one look per dictation state, and only the idle
/// and recording looks take a tap (task 499). The tests read state and identifiers, never
/// visible words.
final class ComposerMicLookTests: XCTestCase {

    /// Every dictation state maps to its one look, so an added phase cannot silently fall
    /// back to a tappable mic.
    func testEachDictationStateHasItsOwnLook() {
        XCTAssertEqual(ComposerMicLook.of(.idle), .record)
        XCTAssertEqual(ComposerMicLook.of(.recording), .stop)
        XCTAssertEqual(ComposerMicLook.of(.starting), .waiting(.starting))
        XCTAssertEqual(ComposerMicLook.of(.downloading), .waiting(.downloading))
        XCTAssertEqual(ComposerMicLook.of(.finishing), .waiting(.finishing))
    }

    /// The bug this task fixes: a mic that looks the same while it takes no tap. The waiting
    /// control's `disabled` reads `acceptsTap`, so only idle and recording accept one.
    func testOnlyIdleAndRecordingTakeATap() {
        XCTAssertTrue(ComposerMicLook.of(.idle).acceptsTap)
        XCTAssertTrue(ComposerMicLook.of(.recording).acceptsTap)
        for wait in ComposerMicLook.Wait.allCases {
            XCTAssertFalse(ComposerMicLook.waiting(wait).acceptsTap, wait.rawValue)
        }
    }

    /// Found in PR #537's review: while dictation started or downloaded its model, the
    /// spinner replaced the reply's stop circle, so a long download left a streaming reply
    /// with no stop. The spinner now takes only the mic's place.
    func testStopReplyStaysBesideTheDictationWait() {
        let waits: [(DictationState, ComposerMicLook.Wait)] = [
            (.starting, .starting), (.downloading, .downloading),
        ]
        for (state, wait) in waits {
            XCTAssertEqual(
                ComposerTrailing.controls(dictation: state, canSend: false, canStopReply: true),
                [.waiting(wait), .stopReply],
                wait.rawValue
            )
        }
        XCTAssertEqual(
            ComposerTrailing.controls(dictation: .idle, canSend: false, canStopReply: true),
            [.record, .stopReply]
        )
    }

    /// Found in PR #537's review: while dictation started, the field stayed editable and
    /// Return still sent, but the spinner hid the send circle. A draft with content shows
    /// send while dictation starts or downloads, as on main.
    func testSendShowsForADraftWhileDictationStarts() {
        for state: DictationState in [.idle, .starting, .downloading] {
            XCTAssertEqual(
                ComposerTrailing.controls(dictation: state, canSend: true, canStopReply: true),
                [.send]
            )
        }
    }

    /// A recording and a finish hold the field, so they show only their own control,
    /// with text or a running reply.
    func testRecordingAndFinishingShowOnlyTheirControl() {
        XCTAssertEqual(
            ComposerTrailing.controls(dictation: .recording, canSend: true, canStopReply: true),
            [.stopDictation]
        )
        XCTAssertEqual(
            ComposerTrailing.controls(dictation: .finishing, canSend: true, canStopReply: true),
            [.waiting(.finishing)]
        )
    }

    /// One identifier per waiting phase, so a UI test finds the phase without reading words.
    func testTheThreeWaitsCarryDistinctIdentifiers() {
        let identifiers = ComposerMicLook.Wait.allCases.map(\.identifier)
        XCTAssertEqual(Set(identifiers).count, 3)
        for identifier in identifiers {
            XCTAssertTrue(identifier.hasPrefix("chat-composer-"), identifier)
        }
        XCTAssertEqual(ComposerMicLook.Wait.starting.identifier, "chat-composer-starting")
        XCTAssertEqual(ComposerMicLook.Wait.downloading.identifier, "chat-composer-downloading")
        XCTAssertEqual(ComposerMicLook.Wait.finishing.identifier, "chat-composer-finishing")
    }

    /// VoiceOver says which phase runs, and no two phases share one sentence.
    func testEveryWaitNamesItsPhase() {
        let keys = ComposerMicLook.Wait.allCases.map(\.label.key)
        XCTAssertEqual(Set(keys).count, 3)
    }

    /// Task 803: the send circle is the arrow while idle and the queue
    /// glyph while Max replies, with distinct label, value and icon.
    func testSendLookFollowsTheReply() {
        XCTAssertEqual(ComposerSendLook.of(replying: false), .idle)
        XCTAssertEqual(ComposerSendLook.of(replying: true), .queue)
        XCTAssertEqual(ComposerSendLook.idle.icon, .send)
        XCTAssertEqual(ComposerSendLook.queue.icon, .queue)
        XCTAssertEqual(ComposerSendLook.queue.icon.lucideName, "list-ordered")
        XCTAssertEqual(ComposerSendLook.idle.value, "idle")
        XCTAssertEqual(ComposerSendLook.queue.value, "queue")
        XCTAssertNotEqual(ComposerSendLook.idle.label.key, ComposerSendLook.queue.label.key)
    }
}
