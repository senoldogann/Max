import Foundation
import XCTest
@testable import MaxKit

/// The pending-approval poll diff: which ids are new since the last poll.
final class ApprovalPollingTests: XCTestCase {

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

    func testEveryPendingApprovalIsNewOnTheFirstPoll() {
        let fresh = newPendingApprovals(
            seenIDs: [], pending: [approval("a2"), approval("a1")]
        )
        XCTAssertEqual(fresh.map(\.id), ["a2", "a1"])
    }

    func testSeenApprovalsAreNotNewAgain() {
        let fresh = newPendingApprovals(
            seenIDs: ["a1"], pending: [approval("a2"), approval("a1")]
        )
        XCTAssertEqual(fresh.map(\.id), ["a2"])
    }

    func testNothingIsNewWhenThePollRepeats() {
        let pending = [approval("a2"), approval("a1")]
        let fresh = newPendingApprovals(seenIDs: ["a1", "a2"], pending: pending)
        XCTAssertTrue(fresh.isEmpty)
    }

    func testAnEmptyPollHasNothingNew() {
        XCTAssertTrue(newPendingApprovals(seenIDs: ["a1"], pending: []).isEmpty)
    }

    func testAnIDRepeatedInOnePollIsReportedOnce() {
        let fresh = newPendingApprovals(
            seenIDs: [], pending: [approval("a1"), approval("a1")]
        )
        XCTAssertEqual(fresh.map(\.id), ["a1"])
    }

    func testAnApprovalThatLeftAndCameBackIsStillNotNew() {
        // The caller keeps every id it has seen, so a reappearing id is seen.
        var seen: Set<String> = []
        seen.formUnion(
            newPendingApprovals(seenIDs: seen, pending: [approval("a1")]).map(\.id)
        )
        XCTAssertTrue(newPendingApprovals(seenIDs: seen, pending: []).isEmpty)
        XCTAssertTrue(
            newPendingApprovals(seenIDs: seen, pending: [approval("a1")]).isEmpty
        )
    }
}
