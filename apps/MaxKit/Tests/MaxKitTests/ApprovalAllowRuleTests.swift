import Foundation
import XCTest

@testable import MaxKit

/// The one rule that decides whether an approval offers Allow, and the
/// decision for an Allow tapped on a notification.
final class ApprovalAllowRuleTests: XCTestCase {
    private func approval(
        id: String, category: ApprovalCategory, categories: [ApprovalCategory]
    ) -> Approval {
        Approval(
            id: id, runID: "r1", tool: "tool", category: category, categories: categories,
            summary: "Summary", status: .pending, createdAt: "2026-12-13T08:00:00+00:00",
            decidedAt: nil, decidedByDevice: nil
        )
    }

    private func decoded(_ json: String) throws -> Approval {
        try JSONDecoder().decode(Approval.self, from: Data(json.utf8))
    }

    func testKnownCategoriesOfferAllow() {
        let known = approval(id: "a1", category: .send, categories: [.desktopControl, .send])
        XCTAssertTrue(approvalOffersAllow(known))
    }

    func testUnknownPrimaryCategoryOffersOnlyDeny() {
        let unknown = approval(
            id: "a1", category: .unknown(raw: "future_category"), categories: [.unknown(raw: "future_category")]
        )
        XCTAssertFalse(approvalOffersAllow(unknown))
    }

    /// The primary category counts even when the array lists only known
    /// ones, so an inconsistent payload fails closed.
    func testUnknownPrimaryWithKnownArrayOffersOnlyDeny() {
        let unknown = approval(id: "a1", category: .unknown(raw: "future_category"), categories: [.send])
        XCTAssertFalse(approvalOffersAllow(unknown))
    }

    func testUnknownCategoryAmongKnownOnesOffersOnlyDeny() {
        let mixed = approval(
            id: "a1", category: .send,
            categories: [.desktopControl, .unknown(raw: "future_category"), .send]
        )
        XCTAssertFalse(approvalOffersAllow(mixed))
    }

    /// An approval never has no categories: an empty or missing array reads
    /// as `[category]`, so the primary category alone decides.
    func testEmptyCategoriesReadAsThePrimaryCategory() throws {
        let row = #"{"id":"a1","run_id":"r1","tool":"t","category":"%@","categories":[],"summary":"S","status":"pending","created_at":"2026-12-13T08:00:00+00:00"}"#
        let known = try decoded(row.replacingOccurrences(of: "%@", with: "send"))
        let unknown = try decoded(row.replacingOccurrences(of: "%@", with: "future_category"))
        XCTAssertEqual(known.categories, [.send])
        XCTAssertTrue(approvalOffersAllow(known))
        XCTAssertEqual(unknown.categories, [.unknown(raw: "future_category")])
        XCTAssertFalse(approvalOffersAllow(unknown))
        XCTAssertFalse(approvalOffersAllow(approval(id: "a1", category: .unknown(raw: "x"), categories: [])))
    }

    /// Task 459: this app knows Run Commands and can show its approval
    /// in-app. The engine's separate notification policy does not offer
    /// Allow for command details on the lock screen.
    func testRunCommandsIsKnownToTheInAppApprovalRule() throws {
        let row = #"{"id":"a1","run_id":"r1","tool":"t","category":"run_commands","categories":[],"summary":"S","status":"pending","created_at":"2026-12-13T08:00:00+00:00"}"#
        let approval = try decoded(row)
        XCTAssertEqual(approval.category, .runCommands)
        XCTAssertEqual(approval.categories, [.runCommands])
        XCTAssertTrue(approvalOffersAllow(approval))
    }

    /// The chat card's approval reads the same rule.
    func testChatApprovalReadsTheSameRule() {
        func card(_ categories: [ApprovalCategory]) -> ChatApproval {
            ChatApproval(
                id: "a1", category: .send, categories: categories, summary: "S",
                status: .pending, afterMessageID: nil, isDeciding: false, decisionError: nil
            )
        }
        XCTAssertTrue(approvalOffersAllow(card([.send])))
        XCTAssertFalse(approvalOffersAllow(card([.send, .unknown(raw: "future_category")])))
    }

    func testNotificationAllowIsSentWhenPendingAndOffered() {
        let pending = [approval(id: "a1", category: .send, categories: [.send])]
        XCTAssertEqual(notificationAllowDecision(approvalID: "a1", pending: pending), .send)
    }

    func testNotificationAllowIsRefusedWhenPendingAndNotOffered() {
        let pending = [
            approval(id: "a0", category: .send, categories: [.send]),
            approval(
                id: "a1", category: .unknown(raw: "future_category"),
                categories: [.desktopControl, .unknown(raw: "future_category"), .unknown(raw: "teleport")]
            ),
        ]
        XCTAssertEqual(
            notificationAllowDecision(approvalID: "a1", pending: pending),
            .refuse(unknownCategories: ["future_category", "teleport"])
        )
        XCTAssertEqual(notificationAllowDecision(approvalID: "a0", pending: pending), .send)
    }

    /// An approval no longer pending is sent: maxd answers that it was
    /// already decided, as before.
    func testNotificationAllowIsSentWhenNotInThePendingList() {
        let pending = [approval(id: "a2", category: .unknown(raw: "future_category"), categories: [])]
        XCTAssertEqual(notificationAllowDecision(approvalID: "a1", pending: pending), .send)
    }

    func testNotificationAllowIsSentWhenNothingIsPending() {
        XCTAssertEqual(notificationAllowDecision(approvalID: "a1", pending: []), .send)
    }
}
