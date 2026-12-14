import Foundation
import XCTest
@testable import MaxKit

/// The inspector Approvals segment's listing rule (task 265, decision
/// 3319): the approval whose chat card is on screen stands down, the
/// one the panel was opened on does not.
final class ApprovalInspectorListingTests: XCTestCase {

    private func approval(_ id: String) -> Approval {
        Approval(
            id: id,
            runID: "run-\(id)",
            tool: "send_message",
            category: .send,
            categories: [.send],
            summary: "Send the reply",
            status: .pending,
            createdAt: "2026-12-10T10:00:00Z",
            decidedAt: nil,
            decidedByDevice: nil
        )
    }

    func testListsEveryPendingApprovalWhenNoCardIsOnScreen() {
        let listed = inspectorListedApprovals(
            pending: [approval("a1"), approval("a2")],
            onScreenApprovalID: nil,
            highlightedApprovalID: nil
        )
        XCTAssertEqual(listed.map(\.id), ["a1", "a2"])
    }

    func testTheApprovalOnScreenStandsDown() {
        let listed = inspectorListedApprovals(
            pending: [approval("a1"), approval("a2")],
            onScreenApprovalID: "a1",
            highlightedApprovalID: nil
        )
        XCTAssertEqual(listed.map(\.id), ["a2"])
    }

    func testTheApprovalOpenedOnIsListedEvenOnScreen() {
        let listed = inspectorListedApprovals(
            pending: [approval("a1"), approval("a2")],
            onScreenApprovalID: "a1",
            highlightedApprovalID: "a1"
        )
        XCTAssertEqual(listed.map(\.id), ["a1", "a2"])
    }
}
