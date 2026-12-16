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
            .alreadyShowing
        )
    }

    /// Regression (task 433, slice 3, the leftover t3 named after
    /// slice 2): the sheet opened on Activity, the owner moved to
    /// Approvals by hand, and a push then asked for Activity. The
    /// root only knew the opening segment, so the push rewrote the
    /// presented item with the value it already held, no change
    /// reached the sheet, and the tap landed nowhere. With the
    /// root tracking the manual change, the presented segment is
    /// Approvals and the same push switches back.
    func testPushForOpeningSegmentAfterManualChangeSwitches() {
        var presentedSegment: Segment? = .activity
        // The manual change, written back to the root by the sheet.
        presentedSegment = .approvals
        XCTAssertEqual(
            profileSheetPresentation(
                requested: Segment.activity, presentedSegment: presentedSegment,
                isSettingsPresented: false
            ),
            .switchSegment(.activity)
        )
        XCTAssertEqual(
            profileSheetPresentation(
                requested: Segment.approvals, presentedSegment: presentedSegment,
                isSettingsPresented: false
            ),
            .alreadyShowing
        )
    }
}
