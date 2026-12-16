import XCTest
@testable import MaxKitCore

/// Asking for the profile sheet while another sheet is up (task 433,
/// M98): a push tap used to dismiss Settings and present the profile
/// in one update, which drops the presentation, and to rewrite the
/// presented segment, which never moved the open sheet.
final class ProfileSheetPresentationTests: XCTestCase {

    private enum Segment: Equatable {
        case activity
        case approvals
    }

    func testNoSheetUpPresentsNow() {
        XCTAssertEqual(
            profileSheetPresentation(
                requested: Segment.approvals, presentedSegment: nil,
                isSettingsPresented: false
            ),
            .present(.approvals)
        )
    }

    func testSettingsUpPresentsAfterItDismisses() {
        XCTAssertEqual(
            profileSheetPresentation(
                requested: Segment.approvals, presentedSegment: nil,
                isSettingsPresented: true
            ),
            .presentAfterSettingsDismisses(.approvals)
        )
    }

    func testProfileUpOnAnotherSegmentSwitchesInPlace() {
        XCTAssertEqual(
            profileSheetPresentation(
                requested: Segment.approvals, presentedSegment: .activity,
                isSettingsPresented: false
            ),
            .switchSegment(.approvals)
        )
    }

    func testProfileUpOnTheSameSegmentStays() {
        XCTAssertEqual(
            profileSheetPresentation(
                requested: Segment.activity, presentedSegment: .activity,
                isSettingsPresented: false
            ),
            .switchSegment(.activity)
        )
    }
}
