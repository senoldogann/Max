import XCTest
@testable import MaxKit

final class SkillEditDraftTests: XCTestCase {
    func testConflictKeepsExactDraftAndDoesNotAdvanceUntilExplicitReview() {
        var draft = SkillEditDraft(source: snapshot(revision: 1))
        draft.title = "My title"
        draft.instructions = " first  line\n<https://example.test>\n"
        draft.markChanged()

        XCTAssertNil(draft.expectedRevision)
        XCTAssertTrue(draft.showCurrent(snapshot(revision: 2)))
        XCTAssertNil(draft.expectedRevision)
        XCTAssertEqual(draft.current?.revision, 2)
        XCTAssertEqual(draft.source.revision, 1)
        XCTAssertEqual(draft.title, "My title")
        XCTAssertEqual(draft.instructions, " first  line\n<https://example.test>\n")

        draft.useReviewedRevision()

        XCTAssertEqual(draft.expectedRevision, 2)
        XCTAssertEqual(draft.title, "My title")
        XCTAssertEqual(draft.instructions, " first  line\n<https://example.test>\n")
    }

    func testWrongIdentityAndNonAdvancingRevisionCannotClearConflict() {
        var draft = SkillEditDraft(source: snapshot(revision: 2))
        draft.markChanged()

        XCTAssertFalse(draft.showCurrent(snapshot(revision: 2)))
        XCTAssertFalse(draft.showCurrent(snapshot(id: "other", revision: 3)))
        draft.useReviewedRevision()

        XCTAssertNil(draft.expectedRevision)
        XCTAssertEqual(draft.source.revision, 2)
    }

    private func snapshot(id: String = "skill-id", revision: Int) -> EditableSkillSnapshot {
        EditableSkillSnapshot(id: id, slug: "notes", revision: revision, title: "Current", instructions: "Current text")
    }
}
