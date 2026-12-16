import Foundation
import XCTest
@testable import MaxKitCore

/// Tasks 830, 933, 937, 943: the pill is absent only on a verified off;
/// unknown, failed and expired reads show checking, so a mode that
/// may be on is never silent absence (dot's review of #1072).
final class NeverAskPillTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_000)
    /// One pairing's generation; another pairing at the same
    /// address is a different generation (task 937).
    private let engine = "pairing-a"
    private let replacement = "pairing-b"

    private func shown(
        _ state: NeverAskIndicatorState, after seconds: TimeInterval = 0
    ) -> NeverAskIndicator {
        state.indicator(for: engine, now: t0.addingTimeInterval(seconds))
    }

    private func verified(_ on: Bool, revision: Int = 1) -> NeverAskIndicatorState {
        NeverAskIndicatorState().binding(to: engine).recording(
            on: on, revision: revision, connection: engine, at: t0
        )
    }

    /// Relaunch with the mode on: unknown is checking, never absent,
    /// until the first read verifies it.
    func testUnknownIsCheckingUntilVerified() {
        XCTAssertEqual(shown(NeverAskIndicatorState()), .checking)
        XCTAssertEqual(shown(verified(true)), .on)
        XCTAssertEqual(shown(verified(false)), .hidden)
    }

    /// Cross-device enable: a newer revision moves verified off to
    /// on; a stale answer landing late moves nothing.
    func testRevisionOrdering() {
        let off = verified(false, revision: 4)
        let on = off.recording(on: true, revision: 5, connection: engine, at: t0)
        XCTAssertEqual(shown(on), .on)
        XCTAssertEqual(
            shown(on.recording(on: false, revision: 4, connection: engine, at: t0)), .on)
        // An equal revision is the same policy: it re-verifies.
        let failed = on.recordingFailure(connection: engine)
        XCTAssertEqual(
            shown(failed.recording(on: true, revision: 5, connection: engine, at: t0)), .on)
    }

    /// A failed read is checking from every prior state, including
    /// verified on: the pill never just disappears.
    func testFailureIsCheckingFromEveryState() {
        XCTAssertEqual(
            shown(NeverAskIndicatorState().binding(to: engine)
                .recordingFailure(connection: engine)), .checking)
        XCTAssertEqual(shown(verified(false).recordingFailure(connection: engine)), .checking)
        XCTAssertEqual(shown(verified(true).recordingFailure(connection: engine)), .checking)
    }

    /// Expiry: verified inside the window, checking past it, from
    /// both on and off; the store's expired flag reads the same.
    func testExpiryIsChecking() {
        XCTAssertEqual(shown(verified(false), after: 29), .hidden)
        XCTAssertEqual(shown(verified(false), after: 31), .checking)
        XCTAssertEqual(shown(verified(true), after: 31), .checking)
        var flagged = verified(true)
        flagged.verificationExpired = true
        XCTAssertEqual(shown(flagged), .checking)
    }

    /// Known-unsupported hides; a newer support answer changing
    /// drops the reading; another pairing's state never shows
    /// for this one.
    func testUnsupportedAndOtherEndpoints() {
        let unsupported = NeverAskIndicatorState().binding(to: engine)
            .recordingSupport(false, connection: engine, at: t0)
        XCTAssertEqual(shown(unsupported), .hidden)
        let downgraded = verified(true)
            .recordingSupport(
                true, connection: engine, at: t0.addingTimeInterval(1))
            .recordingSupport(
                false, connection: engine, at: t0.addingTimeInterval(2))
        XCTAssertEqual(shown(downgraded), .hidden)
        XCTAssertEqual(
            verified(true).indicator(for: replacement, now: t0),
            .checking
        )
        XCTAssertEqual(
            shown(verified(true).recordingFailure(connection: replacement)), .on)
    }

    /// Task 937: a fresh successful policy answer beats an older
    /// unsupported snapshot, so a Settings adopt of never-ask on
    /// shows the active pill instead of hiding it.
    func testFreshPolicyBeatsStaleUnsupported() {
        let unsupported = NeverAskIndicatorState().binding(to: engine)
            .recordingSupport(false, connection: engine, at: t0)
        XCTAssertEqual(shown(unsupported), .hidden)
        let adopted = unsupported.recording(
            on: true, revision: 1, connection: engine, at: t0)
        XCTAssertEqual(shown(adopted), .on)
        // And a fresh verified off after the snapshot is hidden
        // by verification, not by the stale capability reading.
        let off = unsupported.recording(
            on: false, revision: 1, connection: engine, at: t0)
        XCTAssertEqual(shown(off), .hidden)
        XCTAssertEqual(
            shown(off.recordingFailure(connection: engine)), .checking)
    }

    /// Task 943 (dot's static review of #1112): fresh "on", then
    /// a cached "unsupported" fetched before that policy evidence,
    /// then a newly authenticated engine version. The cached
    /// reading never hides the pill; only the fresh unsupported
    /// reading from the new version turns it off.
    func testCachedUnsupportedNeverOverridesFreshOn() {
        let on = verified(true)
        let cached = on.recordingSupport(
            false, connection: engine, at: t0.addingTimeInterval(-10))
        XCTAssertEqual(shown(cached), .on)
        // The same instant is not newer evidence either.
        XCTAssertEqual(
            shown(on.recordingSupport(false, connection: engine, at: t0)),
            .on)
        let freshVersion = cached.recordingSupport(
            false, connection: engine, at: t0.addingTimeInterval(5))
        XCTAssertEqual(shown(freshVersion, after: 5), .hidden)
        // A cached "supported" older than that fresh answer is
        // stale too and resurrects nothing.
        XCTAssertEqual(
            shown(
                freshVersion.recordingSupport(
                    true, connection: engine, at: t0.addingTimeInterval(4)),
                after: 5),
            .hidden)
    }

    /// Task 937: a replacement pairing at the same address starts
    /// checking, its stored revision cleared, and the replaced
    /// client's late answer or failure is ignored.
    func testReplacementAtSameAddressStartsChecking() {
        let before = verified(true, revision: 9)
        XCTAssertEqual(shown(before), .on)
        let replaced = before.binding(to: replacement)
        XCTAssertEqual(
            replaced.indicator(for: replacement, now: t0), .checking)
        // A late answer from the replaced client verifies nothing.
        let late = replaced.recording(
            on: false, revision: 99, connection: engine, at: t0)
        XCTAssertEqual(late.indicator(for: replacement, now: t0), .checking)
        XCTAssertEqual(
            replaced.recordingFailure(connection: engine)
                .indicator(for: replacement, now: t0), .checking)
        // The replacement verifies for itself; a lower revision
        // counts, because the old revision was cleared with it.
        let verifiedB = replaced.recording(
            on: true, revision: 1, connection: replacement, at: t0)
        XCTAssertEqual(verifiedB.indicator(for: replacement, now: t0), .on)
        // Binding the same pairing again keeps its reading.
        XCTAssertEqual(
            verifiedB.binding(to: replacement)
                .indicator(for: replacement, now: t0), .on)
    }

    func testRefreshIsDueWithoutAnAttemptAndAfterTheInterval() {
        XCTAssertTrue(neverAskRefreshDue(lastAttempt: nil, now: t0, interval: 15))
        XCTAssertFalse(neverAskRefreshDue(
            lastAttempt: t0.addingTimeInterval(-14), now: t0, interval: 15))
        XCTAssertTrue(neverAskRefreshDue(
            lastAttempt: t0.addingTimeInterval(-15), now: t0, interval: 15))
        // A clock that moved backwards is not due; forced refetches
        // on appear and foreground are unaffected.
        XCTAssertFalse(neverAskRefreshDue(
            lastAttempt: t0.addingTimeInterval(60), now: t0, interval: 15))
    }
}
