import XCTest
@testable import MaxKit

/// Found by review-468: the Mac notifier took down, and forgot, the
/// failure notice of an approval still pending but past its 30-item
/// poll page. It now follows the iPhone's `pendingLimit` rule.
final class DecidedApprovalIDsTests: XCTestCase {
    func testAFullPageDecidesNothing() {
        let page = (0..<30).map { "page-\($0)" }
        XCTAssertEqual(
            decidedApprovalIDs(remembered: ["off-page", "page-0"], pendingApprovalIDs: page, pendingLimit: 30),
            []
        )
        XCTAssertEqual(
            decidedApprovalIDs(
                remembered: ["off-page"], pendingApprovalIDs: page + ["page-30"], pendingLimit: 30
            ),
            []
        )
    }

    func testAShortPageDecidesOnlyWhatIsNoLongerPending() {
        XCTAssertEqual(
            decidedApprovalIDs(
                remembered: ["decided", "pending"], pendingApprovalIDs: ["pending", "new"], pendingLimit: 30
            ),
            ["decided"]
        )
        XCTAssertEqual(
            decidedApprovalIDs(remembered: ["decided"], pendingApprovalIDs: [], pendingLimit: 30),
            ["decided"]
        )
    }
}
