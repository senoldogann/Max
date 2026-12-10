import Foundation
import XCTest
@testable import MaxKit

/// The approval card's pure logic: transcript events, decisions and decoding.
final class ApprovalTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)

    private func running() -> ChatTranscript {
        startingRun(with: "Send the reply", at: now, in: .idle(messages: []))
    }

    private func requested(
        _ id: String, in transcript: ChatTranscript
    ) -> ChatTranscript {
        applying(
            .approvalRequested(id: id, category: .send, summary: "Send the reply to Acme"),
            at: now,
            to: transcript
        )
    }

    func testRequestedApprovalIsPendingAndTheAvatarWaits() {
        let transcript = requested("a1", in: running())

        XCTAssertEqual(transcript.approvals.count, 1)
        XCTAssertEqual(transcript.approvals[0].category, .send)
        XCTAssertEqual(transcript.approvals[0].summary, "Send the reply to Acme")
        XCTAssertEqual(transcript.approvals[0].status, .pending)
        XCTAssertEqual(transcript.approvals[0].afterMessageID, transcript.messages.last?.id)
        XCTAssertTrue(transcript.hasPendingApproval)
        XCTAssertEqual(
            resolveAvatarState(avatarSnapshot(of: transcript, isConnected: true)), .askRisky
        )

        let replayed = requested("a1", in: transcript)
        XCTAssertEqual(replayed.approvals.count, 1)
    }

    func testResolvedApprovalShowsItsFinalState() {
        for resolution in [ApprovalResolution.allowed, .denied, .expired] {
            let transcript = applying(
                .approvalResolved(id: "a1", status: resolution),
                at: now,
                to: requested("a1", in: running())
            )
            XCTAssertEqual(transcript.approvals[0].status, ApprovalStatus(resolution))
            XCTAssertFalse(transcript.hasPendingApproval)
        }
    }

    func testTwoApprovalsInOneRunResolveOneAtATime() {
        var transcript = requested("a1", in: running())
        transcript = requested("a2", in: transcript)
        XCTAssertEqual(transcript.approvals.map(\.id), ["a1", "a2"])
        XCTAssertTrue(transcript.hasPendingApproval)

        transcript = applying(
            .approvalResolved(id: "a1", status: .allowed), at: now, to: transcript
        )
        XCTAssertEqual(transcript.approvals.map(\.status), [.allowed, .pending])
        XCTAssertTrue(transcript.hasPendingApproval)

        transcript = applying(
            .approvalResolved(id: "a2", status: .denied), at: now, to: transcript
        )
        XCTAssertEqual(transcript.approvals.map(\.status), [.allowed, .denied])
        XCTAssertFalse(transcript.hasPendingApproval)
    }

    func testDecisionFlowMarksDecidingThenTheFinalState() throws {
        var transcript = decidingApproval(id: "a1", in: requested("a1", in: running()))
        XCTAssertTrue(transcript.approvals[0].isDeciding)

        let decided = try JSONDecoder().decode(
            Approval.self, from: Data(Self.decidedJSON.utf8)
        )
        transcript = decidedApproval(decided, in: transcript)
        XCTAssertEqual(transcript.approvals[0].status, .allowed)
        XCTAssertFalse(transcript.approvals[0].isDeciding)
        XCTAssertNil(transcript.approvals[0].decisionError)
    }

    func testFailedDecisionKeepsTheCardPendingWithMaxdsMessage() {
        let message = decisionErrorMessage(
            for: MaxClientError.http(
                statusCode: 409,
                body: #"{"detail":"This approval is no longer pending."}"#
            )
        )
        XCTAssertEqual(message, "This approval is no longer pending.")

        var transcript = decidingApproval(id: "a1", in: requested("a1", in: running()))
        transcript = failingApprovalDecision(id: "a1", message: message, in: transcript)
        XCTAssertEqual(transcript.approvals[0].status, .pending)
        XCTAssertFalse(transcript.approvals[0].isDeciding)
        XCTAssertEqual(transcript.approvals[0].decisionError, message)

        let resolved = applying(
            .approvalResolved(id: "a1", status: .expired), at: now, to: transcript
        )
        let failedLate = failingApprovalDecision(id: "a1", message: message, in: resolved)
        XCTAssertEqual(failedLate.approvals[0].status, .expired)
        XCTAssertNil(failedLate.approvals[0].decisionError)
    }

    func testApprovalDecodesApprovalOut() throws {
        let approval = try JSONDecoder().decode(
            Approval.self, from: Data(Self.decidedJSON.utf8)
        )
        XCTAssertEqual(approval.id, "a1")
        XCTAssertEqual(approval.runID, "r1")
        XCTAssertEqual(approval.tool, "send_message")
        XCTAssertEqual(approval.category, .send)
        XCTAssertEqual(approval.summary, "Send the reply to Acme")
        XCTAssertEqual(approval.status, .allowed)
        XCTAssertEqual(approval.createdAt, "2026-12-10T04:30:00+00:00")
        XCTAssertEqual(approval.decidedAt, "2026-12-10T04:30:05+00:00")
        XCTAssertEqual(approval.decidedByDevice, 3)

        let pending = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a2","run_id":"r1","tool":"delete_file","category":"delete","summary":"Delete 12 notes","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(pending.status, .pending)
        XCTAssertNil(pending.decidedAt)
        XCTAssertNil(pending.decidedByDevice)
    }

    func testCategoryLabels() {
        XCTAssertEqual(ApprovalCategory.payment.label, "Payment")
        XCTAssertEqual(ApprovalCategory.send.label, "Send")
        XCTAssertEqual(ApprovalCategory.delete.label, "Delete")
        XCTAssertEqual(ApprovalCategory.systemSettings.label, "System settings")
    }

    private static let decidedJSON =
        #"{"id":"a1","run_id":"r1","tool":"send_message","category":"send","summary":"Send the reply to Acme","status":"allowed","created_at":"2026-12-10T04:30:00+00:00","decided_at":"2026-12-10T04:30:05+00:00","decided_by_device":3}"#
}
