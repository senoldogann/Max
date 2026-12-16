import XCTest
@testable import MaxKitCore

final class ProfileSheetItemTests: XCTestCase {

    /// Found by the owner on the iPhone: opening the profile and tapping
    /// a tab dropped the whole sheet down and presented it again. The
    /// sheet's item was the segment itself, whose id is its raw value, so
    /// every tab switch changed the item's identity. The item keeps one
    /// identity for every segment, so a switch changes the content only.
    func testSwitchingSegmentKeepsTheSheetIdentity() {
        let segments = ["activity", "approvals", "liveView", "schedules", "soulAndMemory"]
        let ids = Set(segments.map { ProfileSheetItem(segment: $0).id })
        XCTAssertEqual(ids.count, 1)
    }

    func testItemsCompareBySegment() {
        XCTAssertEqual(ProfileSheetItem(segment: "activity"), ProfileSheetItem(segment: "activity"))
        XCTAssertNotEqual(ProfileSheetItem(segment: "activity"), ProfileSheetItem(segment: "approvals"))
    }
}
