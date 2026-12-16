import Foundation
import XCTest
@testable import MaxKit

/// The Allow rule's unknown categories: an action this app does not know
/// decodes and round-trips, and the card explains instead of offering Allow.
/// Also the one rule that decides whether an approval offers Allow, and the
/// decision for an Allow tapped on a notification.
final class ApprovalAllowRuleTests: ApprovalTestCase {

    /// An unknown category from a newer engine decodes over REST instead
    /// of dropping the whole approvals list, and round-trips unchanged.
    func testUnknownCategoryDecodesFromRESTAndRoundTrips() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a9","run_id":"r1","tool":"teleport","category":"teleport","summary":"Teleport","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(approval.category, .unknown(raw: "teleport"))
        XCTAssertTrue(approval.category.isUnknown)
        XCTAssertEqual(approval.category.rawValue, "teleport")

        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.category, .unknown(raw: "teleport"))
    }

    /// An unknown value in the array decodes as `.unknown` and round-trips,
    /// instead of dropping the whole approvals list.
    func testUnknownCategoryInTheArrayDecodesAndRoundTrips() throws {
        let approval = try JSONDecoder().decode(
            Approval.self,
            from: Data(
                #"{"id":"a7","run_id":"r1","tool":"teleport","category":"send","categories":["desktop_control","teleport","send"],"summary":"Send","status":"pending","created_at":"2026-12-10T04:31:00+00:00","decided_at":null,"decided_by_device":null}"#
                    .utf8
            )
        )
        XCTAssertEqual(
            approval.categories, [.desktopControl, .unknown(raw: "teleport"), .send]
        )
        let decoded = try JSONDecoder().decode(
            Approval.self, from: JSONEncoder().encode(approval)
        )
        XCTAssertEqual(decoded.categories, approval.categories)
    }

    /// The unknown-category note's English and Turkish copy, resolved from
    /// the catalog: the card shows this line instead of offering Allow.
    func testUnknownCategoryNote() {
        let key: String.LocalizationValue =
            "Max asks about an action this app does not know yet; update this app to allow it."
        XCTAssertEqual(
            englishString(key, table: "Chat"),
            "Max asks about an action this app does not know yet; update this app to allow it."
        )
        let turkish = String(localized: LocalizedStringResource(
            key, table: "Chat", locale: Locale(identifier: "tr"), bundle: .module
        ))
        XCTAssertEqual(
            turkish,
            "Max, bu uygulamanın henüz bilmediği bir işlem için onay istiyor; izin vermek için bu uygulamayı güncelle."
        )
    }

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

    /// The card's third answer allows and stores the rule; the plain
    /// answers never carry the flag (task 246).
    func testCardDecisionMapping() {
        XCTAssertTrue(ApprovalCardDecision.allow.allow)
        XCTAssertFalse(ApprovalCardDecision.allow.alwaysAllowSite)
        XCTAssertTrue(ApprovalCardDecision.alwaysAllowSite.allow)
        XCTAssertTrue(ApprovalCardDecision.alwaysAllowSite.alwaysAllowSite)
        XCTAssertFalse(ApprovalCardDecision.deny.allow)
        XCTAssertFalse(ApprovalCardDecision.deny.alwaysAllowSite)
    }

    /// Only the run grant names a scope; the other answers leave it to
    /// `approvalDecisionScope` (tasks 392 and 246 merged on one card).
    func testCardDecisionScope() {
        XCTAssertTrue(ApprovalCardDecision.allowForRun.allow)
        XCTAssertFalse(ApprovalCardDecision.allowForRun.alwaysAllowSite)
        XCTAssertEqual(ApprovalCardDecision.allowForRun.scope, .run)
        XCTAssertNil(ApprovalCardDecision.allow.scope)
        XCTAssertNil(ApprovalCardDecision.alwaysAllowSite.scope)
        XCTAssertNil(ApprovalCardDecision.deny.scope)
    }

    /// The offer the event carried reaches the chat card unchanged,
    /// exact scheme and host, so the third option names it as stored.
    func testChatCardCarriesTheSiteOffer() {
        let request = ApprovalRequestedEvent(
            id: "a1", category: .webBrowsing, categories: [.webBrowsing],
            summary: "Open example.com", alwaysAllowSite: "https://example.com"
        )
        let transcript = requestingApproval(request, in: ChatTranscript.idle(messages: []))
        XCTAssertEqual(transcript.approvals.first?.alwaysAllowSite, "https://example.com")
    }
}
