import Foundation
import XCTest
@testable import MaxKit

/// The approval card's pure logic: transcript events, decisions and decoding.
final class ApprovalTests: ApprovalTestCase {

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

    func testChatDecisionFailureUsesTheAppsOwnWords() {
        XCTAssertEqual(
            approvalDecisionErrorText(
                for: MaxClientError.http(statusCode: 409, body: #"{"detail":"engine words"}"#)
            ),
            String(localized: "This approval is no longer pending.", table: "Chat", bundle: .module)
        )
        let proxyDown = MaxClientError.http(statusCode: 502, body: "<html>Bad Gateway</html>")
        XCTAssertEqual(approvalDecisionErrorText(for: proxyDown), ownerFacingErrorText(for: proxyDown))
    }

    func testFailedDecisionKeepsTheCardPendingWithTheAppsOwnWords() {
        // The engine's own detail must not reach the card, even when it
        // happens to word the same outcome: a 409 reads as the app's own
        // sentence, never as the detail maxd answered with.
        let message = approvalDecisionErrorText(
            for: MaxClientError.http(
                statusCode: 409,
                body: #"{"detail":"engine words"}"#
            )
        )
        XCTAssertEqual(message, String(localized: "This approval is no longer pending.", table: "Chat", bundle: .module))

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
        XCTAssertNil(approval.conversationID)
        XCTAssertNil(approval.conversationTitle)
        XCTAssertNil(approval.scheduleID)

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

    func testApprovalDecodesItsSource() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a3","run_id":"r2","tool":"send_message","category":"send","summary":"Send the plan","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null,"conversation_id":"c1","conversation_title":"Trip plan","schedule_id":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.conversationID, "c1")
        XCTAssertEqual(approval.conversationTitle, "Trip plan")
        XCTAssertNil(approval.scheduleID)
    }

    /// Every category an approval covers decodes from the approvals list,
    /// in the engine's order, with the single category the most specific.
    func testApprovalDecodesEveryCategory() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a5","run_id":"r1","tool":"browser_act","category":"send","categories":["web_browsing","desktop_control","send"],"summary":"Send","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.category, .send)
        XCTAssertEqual(approval.categories, [.webBrowsing, .desktopControl, .send])
        XCTAssertEqual(
            approvalCategoryLine(approval.categories, locale: Locale(identifier: "en_US")),
            "Web browsing · Mac control · Send"
        )
        XCTAssertEqual(
            approvalCategoryLine(approval.categories, locale: Locale(identifier: "tr")),
            "Web’de gezinme · Mac’i kontrol etme · Gönder"
        )

        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.categories, approval.categories)
    }

    /// An older engine sent no categories array, and an empty one covers
    /// nothing: both read as the single category, never fewer than today.
    func testApprovalWithoutCategoriesReadsAsTheSingleCategory() throws {
        for extra in ["", #","categories":[]"#] {
            let approval = try JSONDecoder().decode(
                Approval.self,
                from: Data(
                    "{\"id\":\"a6\",\"run_id\":\"r1\",\"tool\":\"memory_write\",\"category\":\"memory\"\(extra),\"summary\":\"Remember\",\"status\":\"pending\",\"created_at\":\"2026-12-10T04:31:00+00:00\",\"decided_at\":null,\"decided_by_device\":null}"
                        .utf8
                )
            )
            XCTAssertEqual(approval.categories, [.memory])
        }
    }

    /// Task 392: scope rides only an allow on a card that offered it.
    /// An older engine never offers it, so the decision body carries
    /// no `scope` key at all; an offered allow names `once` or `run`,
    /// and a deny never carries one.
    func testScopeIsSentOnlyWhenTheCardOfferedIt() throws {
        XCTAssertNil(approvalDecisionScope(offered: false, allow: true, requested: .run))
        XCTAssertNil(approvalDecisionScope(offered: false, allow: true, requested: nil))
        XCTAssertNil(approvalDecisionScope(offered: true, allow: false, requested: .run))
        XCTAssertEqual(approvalDecisionScope(offered: true, allow: true, requested: nil), .once)
        XCTAssertEqual(approvalDecisionScope(offered: true, allow: true, requested: .once), .once)
        XCTAssertEqual(approvalDecisionScope(offered: true, allow: true, requested: .run), .run)

        let unoffered = try decisionBody(
            allow: true,
            scope: approvalDecisionScope(offered: false, allow: true, requested: .run)
        )
        XCTAssertEqual(unoffered.keys.sorted(), ["allow"])
        let run = try decisionBody(
            allow: true,
            scope: approvalDecisionScope(offered: true, allow: true, requested: .run)
        )
        XCTAssertEqual(run["scope"] as? String, "run")
        let once = try decisionBody(
            allow: true,
            scope: approvalDecisionScope(offered: true, allow: true, requested: nil)
        )
        XCTAssertEqual(once["scope"] as? String, "once")
    }

    /// Task 392: `scope_offered` decodes from the approval row and the
    /// requested event, and its absence (an older engine) reads false,
    /// so the card never offers what the engine cannot grant.
    func testScopeOfferedDecodesAndDefaultsFalse() throws {
        let offered = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a7","run_id":"r1","tool":"desktop_act","category":"desktop_control","summary":"Click","status":"pending","created_at":"2026-12-15T10:00:00+00:00","decided_at":null,"decided_by_device":null,"scope_offered":true}"#
                    .utf8
            )
        )
        XCTAssertTrue(offered.scopeOffered)
        let older = try JSONDecoder().decode(Approval.self, from: Data(Self.decidedJSON.utf8))
        XCTAssertFalse(older.scopeOffered)

        let event = try JSONDecoder().decode(
            RunEvent.self,
            from: Data(
                #"{"type":"approval_requested","approval_id":"a7","category":"desktop_control","summary":"Click","scope_offered":true}"#
                    .utf8
            )
        )
        guard case .approvalRequested(let request) = event else {
            return XCTFail("expected approvalRequested, got \(event)")
        }
        XCTAssertTrue(request.scopeOffered)
        let card = requestingApproval(request, in: running()).approvals[0]
        XCTAssertTrue(card.scopeOffered)
    }

    private func decisionBody(allow: Bool, scope: ApprovalScope?) throws -> [String: Any] {
        let data = try JSONEncoder().encode(
            ApprovalDecisionRequest(allow: allow, scope: scope, proof: nil)
        )
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    private static let decidedJSON =
        #"{"id":"a1","run_id":"r1","tool":"send_message","category":"send","summary":"Send the reply to Acme","status":"allowed","created_at":"2026-12-10T04:30:00+00:00","decided_at":"2026-12-10T04:30:05+00:00","decided_by_device":3}"#
}
