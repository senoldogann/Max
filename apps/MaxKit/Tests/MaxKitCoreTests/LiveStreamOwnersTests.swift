import Foundation
import XCTest
@testable import MaxKitCore

/// The shared browser stream stops only when its last owner leaves: the
/// card and the sheet share one model, so closing one never stops the
/// stream while the other is still on screen.
final class LiveStreamOwnersTests: XCTestCase {

    func testFirstOwnerStartsTheStream() {
        var owners = LiveStreamOwners()
        XCTAssertTrue(owners.acquire())
        XCTAssertEqual(owners.count, 1)
    }

    func testSecondOwnerDoesNotStartAgain() {
        var owners = LiveStreamOwners()
        XCTAssertTrue(owners.acquire())
        XCTAssertFalse(owners.acquire())
        XCTAssertEqual(owners.count, 2)
    }

    func testStreamStopsOnlyWhenBothOwnersLeave() {
        var owners = LiveStreamOwners()
        owners.acquire()
        owners.acquire()
        XCTAssertFalse(owners.release())
        XCTAssertEqual(owners.count, 1)
        XCTAssertTrue(owners.release())
        XCTAssertEqual(owners.count, 0)
    }

    func testAnExtraReleaseStopsNothing() {
        var owners = LiveStreamOwners()
        XCTAssertFalse(owners.release())
        XCTAssertEqual(owners.count, 0)
        owners.acquire()
        XCTAssertTrue(owners.release())
        XCTAssertFalse(owners.release())
    }
}
