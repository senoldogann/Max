import Foundation
import XCTest
@testable import MaxKit

/// Task 236: local composer routing keeps the chosen revision sticky, and
/// a chat or connection replacement never adopts an old picker result.
@MainActor
final class SkillComposerSessionTests: DeletedChatTestCase {
    func testTypedExactKeepsPinAcrossCatalogChangeUntilExplicitReview() throws {
        let (session, _) = try makeSession()
        useSkills(in: session)
        session.skillCatalog = [summary(revision: 1)]
        session.setDraft("/saved first")
        XCTAssertEqual(session.skillPin?.revision, 1)

        session.skillCatalog = [summary(revision: 2)]
        session.setDraft("/saved revised arguments")
        XCTAssertEqual(session.skillPin?.revision, 1)
        XCTAssertEqual(session.draft, "/saved revised arguments")
    }

    func testReplacedSelectionCannotApplyStaleChoiceOrAutomaticallyRepinDraft() throws {
        let (session, _) = try makeSession()
        useSkills(in: session)
        let old = summary(revision: 1)
        session.skillCatalog = [old]
        session.setDraft("/saved useful words")
        let scope = session.skillScope

        _ = session.beginSelection()
        let current = summary(revision: 2)
        session.skillCatalog = [current]
        session.chooseSkill(old, in: scope)

        XCTAssertEqual(session.draft, "/saved useful words")
        XCTAssertNil(session.skillPin)
        XCTAssertEqual(session.skillReviewSlug, "saved")
        session.chooseSkill(current, in: session.skillScope)
        XCTAssertEqual(session.skillPin?.revision, 2)
        XCTAssertEqual(session.draft, "/saved useful words")
        XCTAssertNil(session.skillReviewSlug)
    }

    func testVoiceAndUnsupportedEngineKeepSlashDraftWithoutAdmission() async throws {
        let (session, _) = try makeSession()
        useSkills(in: session)
        session.skillCatalog = [summary(revision: 1)]
        session.setDraft("/saved whispered")
        await session.sendFromComposer(spoken: true, language: "en")
        XCTAssertEqual(session.draft, "/saved whispered")
        XCTAssertTrue(session.posts.isEmpty)
        session.updateSkillCapability(false)
        await session.sendFromComposer(spoken: false, language: "en")
        await session.sendSlashAsText(language: "en")
        XCTAssertEqual(session.draft, "/saved whispered")
        XCTAssertTrue(session.posts.isEmpty)
    }

    func testTypedDeletedChatIsNotMistakenForMissingSkillOrRoute() {
        let deleted = MaxClientError.http(statusCode: 404, body: #"{"detail":{"code":"conversation_not_found"}}"#)
        let removed = MaxClientError.http(statusCode: 404, body: #"{"detail":{"code":"skill_unavailable"}}"#)
        let legacy = MaxClientError.http(statusCode: 404, body: #"{"detail":"conversation not found"}"#)
        let noRoute = MaxClientError.http(statusCode: 404, body: #"{"detail":"Not Found"}"#)
        XCTAssertEqual(chatLoadFailure(for: deleted), .gone)
        XCTAssertEqual(chatLoadFailure(for: legacy), .gone)
        XCTAssertEqual(chatLoadFailure(for: removed), .persistent)
        XCTAssertEqual(chatLoadFailure(for: noRoute), .persistent)
    }

    private func useSkills(in session: ChatSession) {
        session.connection = .live
        session.conversationAllowsSkills = true
        session.updateSkillCapability(true)
    }

    private func summary(revision: Int) -> SkillSummary {
        SkillSummary(id: "c4c138eed2f84f989b22eab50c9e6d5f", slug: "saved", revision: revision, title: "Saved")
    }
}
