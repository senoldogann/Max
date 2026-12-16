import XCTest
@testable import MaxKit

final class ReportPanelScreenTests: XCTestCase {
    /// Task 595: a shake on another profile segment retained the opening Activity label.
    func testTheVisibleProfileSegmentWinsOverThePresentationKey() {
        let selection = ReportProfileSelection(openedOn: .activity, visible: .approvals)
        XCTAssertEqual(selection.screen(openedOn: .activity), "profile.approvals")
        XCTAssertEqual(selection.screen(openedOn: .schedules), "profile.schedules")
        XCTAssertNil(selection.screen(openedOn: nil))
    }

    func testProfileAndInspectorUseStableScreenLabels() {
        let rows: [(ReportPanelSegment, String)] = [
            (.activity, "activity"), (.approvals, "approvals"), (.live, "live"),
            (.schedules, "schedules"), (.library, "library"), (.identity, "identity"),
        ]
        for (segment, label) in rows {
            XCTAssertEqual(segment.screen(in: .profile), "profile.\(label)")
            XCTAssertEqual(segment.screen(in: .inspector), "inspector.\(label)")
            XCTAssertTrue(isValidReportScreen(segment.screen(in: .profile)))
            XCTAssertTrue(isValidReportScreen(segment.screen(in: .inspector)))
        }
    }
}
