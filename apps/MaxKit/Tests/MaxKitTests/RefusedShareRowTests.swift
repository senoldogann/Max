import Foundation
import MaxKitShare
import XCTest
@testable import MaxKit

/// The refused row's pure parts (task 444): the stored code
/// maps to its own localized line, an unknown code to the
/// generic one, and the row lists three shares and counts
/// the rest.
final class RefusedShareRowTests: XCTestCase {
    func testEachCodeHasItsOwnReason() {
        XCTAssertEqual(
            shareRefusalReason(.providerRefused).key,
            "Max's model provider could not read this share."
        )
        XCTAssertEqual(
            shareRefusalReason(.tooLarge).key,
            "This share is over Max's 20 MB limit for one message."
        )
        XCTAssertEqual(
            shareRefusalReason(.unsupportedType).key,
            "Max can't take this file type."
        )
        XCTAssertEqual(
            shareRefusalReason(.unavailable).key,
            "The chat this share was for is no longer available."
        )
    }

    func testUnknownCodeShowsTheGenericReason() {
        XCTAssertEqual(
            shareRefusalReason(ShareRefusalCode(rawValue: "from_a_newer_engine")).key,
            "Max could not send this share."
        )
    }

    func testBlockedShareHasItsOwnReason() {
        XCTAssertEqual(
            shareBlockedReason().key,
            "Max could not read this share's saved state."
        )
    }

    func testRowListsThreeAndCountsTheRest() {
        XCTAssertEqual(refusedSharesHidden(count: 0), 0)
        XCTAssertEqual(refusedSharesHidden(count: 3), 0)
        XCTAssertEqual(refusedSharesHidden(count: 5), 2)
    }
}
