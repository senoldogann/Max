import Foundation
import XCTest
@testable import MaxKitCore

/// Task 830: the composer pill shows only on a known on, the policy
/// behind it refetches on the throttle, and a failed refetch keeps
/// the last known state instead of hiding or inventing the pill.
final class NeverAskPillTests: XCTestCase {

    func testPillShowsOnlyWhenTheModeIsKnownOn() {
        XCTAssertTrue(neverAskPillVisible(true))
        XCTAssertFalse(neverAskPillVisible(false))
        XCTAssertFalse(neverAskPillVisible(nil))
    }

    func testRefreshIsDueWithoutAnAttemptAndAfterTheInterval() {
        let now = Date(timeIntervalSince1970: 1_000)
        XCTAssertTrue(
            neverAskRefreshDue(lastAttempt: nil, now: now, interval: 15))
        XCTAssertFalse(
            neverAskRefreshDue(
                lastAttempt: now.addingTimeInterval(-14), now: now, interval: 15))
        XCTAssertTrue(
            neverAskRefreshDue(
                lastAttempt: now.addingTimeInterval(-15), now: now, interval: 15))
        // A clock that moved backwards is not due; forced refetches
        // on appear and foreground are unaffected.
        XCTAssertFalse(
            neverAskRefreshDue(
                lastAttempt: now.addingTimeInterval(60), now: now, interval: 15))
    }

    func testFailedRefreshKeepsTheLastKnownState() {
        XCTAssertEqual(neverAskStateAfterRefresh(current: true, fetched: nil), true)
        XCTAssertEqual(neverAskStateAfterRefresh(current: false, fetched: nil), false)
        XCTAssertNil(neverAskStateAfterRefresh(current: nil, fetched: nil))
        XCTAssertEqual(neverAskStateAfterRefresh(current: true, fetched: false), false)
        XCTAssertEqual(neverAskStateAfterRefresh(current: false, fetched: true), true)
        XCTAssertEqual(neverAskStateAfterRefresh(current: nil, fetched: true), true)
    }
}
