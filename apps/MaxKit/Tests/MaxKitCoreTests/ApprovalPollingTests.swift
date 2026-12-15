import Foundation
import XCTest
@testable import MaxKitCore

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

/// The pure notification-category choice (review-424-r2, r3): a card
/// with a command-kind row gets no Allow action, so the card is opened
/// before allowing; missing details fail closed.
final class ApprovalNotificationKindTests: XCTestCase {

    func testACommandRowOpensTheCardInsteadOfOfferingAllow() {
        XCTAssertEqual(
            approvalNotificationKind(
                details: [ApprovalDetail(label: "Command", value: "rm file", kind: "command")]
            ),
            .openOnly
        )
        XCTAssertEqual(
            approvalNotificationKind(details: [
                ApprovalDetail(label: "Command 1/2", value: "rm", kind: "command"),
                ApprovalDetail(label: "Command 2/2", value: "file", kind: "command"),
                ApprovalDetail(label: "Folder", value: "/Users/owner", kind: "detail"),
            ]),
            .openOnly
        )
    }

    func testMissingDetailsFailClosed() {
        XCTAssertEqual(approvalNotificationKind(details: nil), .openOnly)
    }

    func testOtherCardsKeepTheirActions() {
        XCTAssertEqual(approvalNotificationKind(details: []), .actionable)
        XCTAssertEqual(
            approvalNotificationKind(details: [
                ApprovalDetail(label: "Site", value: "example.com", kind: "detail"),
                ApprovalDetail(label: "Category", value: "Send", kind: "detail"),
            ]),
            .actionable
        )
    }

    /// review-424-r4: a row whose kind is missing (older engine) or
    /// unknown (newer engine) fails closed like a command row.
    func testMissingOrUnknownKindFailsClosed() {
        XCTAssertEqual(
            approvalNotificationKind(details: [
                ApprovalDetail(label: "Site", value: "example.com")
            ]),
            .openOnly
        )
        XCTAssertEqual(
            approvalNotificationKind(details: [
                ApprovalDetail(label: "Site", value: "example.com", kind: "command_v2")
            ]),
            .openOnly
        )
        XCTAssertEqual(
            approvalNotificationKind(details: [
                ApprovalDetail(label: "Site", value: "example.com", kind: "detail"),
                ApprovalDetail(label: "Category", value: "Send"),
            ]),
            .openOnly
        )
    }
}
