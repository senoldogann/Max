import Foundation
import XCTest
@testable import MaxKitCore

/// Tasks 830, 933: the pill is absent only on a verified off;
/// unknown, failed and expired reads show checking, so a mode that
/// may be on is never silent absence (dot's review of #1072).
final class NeverAskPillTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_000)
    private let engine = "http://maxd.test"

    private func shown(
        _ state: NeverAskIndicatorState, after seconds: TimeInterval = 0
    ) -> NeverAskIndicator {
        state.indicator(forEndpoint: engine, now: t0.addingTimeInterval(seconds))
    }

    private func verified(_ on: Bool, revision: Int = 1) -> NeverAskIndicatorState {
        NeverAskIndicatorState().recording(
            on: on, revision: revision, endpoint: engine, at: t0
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
        let on = off.recording(on: true, revision: 5, endpoint: engine, at: t0)
        XCTAssertEqual(shown(on), .on)
        XCTAssertEqual(
            shown(on.recording(on: false, revision: 4, endpoint: engine, at: t0)), .on)
        // An equal revision is the same policy: it re-verifies.
        let failed = on.recordingFailure(endpoint: engine)
        XCTAssertEqual(
            shown(failed.recording(on: true, revision: 5, endpoint: engine, at: t0)), .on)
    }

    /// A failed read is checking from every prior state, including
    /// verified on: the pill never just disappears.
    func testFailureIsCheckingFromEveryState() {
        XCTAssertEqual(
            shown(NeverAskIndicatorState().recordingFailure(endpoint: engine)), .checking)
        XCTAssertEqual(shown(verified(false).recordingFailure(endpoint: engine)), .checking)
        XCTAssertEqual(shown(verified(true).recordingFailure(endpoint: engine)), .checking)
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

    /// Known-unsupported hides; support changing drops the reading;
    /// another endpoint's state never shows for this one.
    func testUnsupportedAndOtherEndpoints() {
        let unsupported = NeverAskIndicatorState()
            .recordingSupport(false, endpoint: engine)
        XCTAssertEqual(shown(unsupported), .hidden)
        let downgraded = verified(true).recordingSupport(true, endpoint: engine)
            .recordingSupport(false, endpoint: engine)
        XCTAssertEqual(shown(downgraded), .hidden)
        XCTAssertEqual(
            verified(true).indicator(forEndpoint: "http://other.test", now: t0),
            .checking
        )
        XCTAssertEqual(
            shown(verified(true).recordingFailure(endpoint: "http://other.test")), .on)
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
