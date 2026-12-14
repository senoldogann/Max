import XCTest
@testable import MaxKit

/// Task 596: every idea kind draws its own glyph, so the ideas list reads at
/// a glance, and a kind this build does not know keeps the neutral one. The
/// tests read the mapping, not the words on screen.
final class IdeaIconTests: XCTestCase {

    func testEveryKnownKindHasItsGlyph() {
        XCTAssertEqual(ideaIcon(.chat), .chat)
        XCTAssertEqual(ideaIcon(.schedule), .clockThree)
        XCTAssertEqual(ideaIcon(.tracking), .bell)
        XCTAssertEqual(ideaIcon(.travel), .globe)
        XCTAssertEqual(ideaIcon(.learning), .lightbulb)
        XCTAssertEqual(ideaIcon(.documents), .fileText)
        XCTAssertEqual(ideaIcon(.goals), .squareCheck)
    }

    func testAnUnknownKindKeepsTheNeutralGlyph() {
        let future: IdeaKind = .unknown("a_value_from_the_future")
        XCTAssertEqual(ideaIcon(future), .more)
        XCTAssertEqual(ideaTint(future), .textSecondary)
    }

    func testOnlyTheScheduleKindCarriesTheStatusBlue() {
        XCTAssertEqual(ideaTint(.schedule), .statusBlue)
        for kind: IdeaKind in [
            .chat, .tracking, .travel, .learning, .documents, .goals, .unknown("future"),
        ] {
            XCTAssertEqual(ideaTint(kind), .textSecondary, "\(kind)")
        }
    }

    func testEveryKindRoundTripsThroughTheWire() {
        let kinds: [IdeaKind] = [
            .chat, .schedule, .tracking, .travel, .learning, .documents, .goals,
            .unknown("a_value_from_the_future"),
        ]
        for kind in kinds {
            XCTAssertEqual(IdeaKind(rawValue: kind.rawValue), kind)
        }
    }

    func testARowOfANewKindCarriesItsGlyphAndTint() {
        let row = ideaRowModel(
            Idea(
                id: "idea-1", title: "A weekend in Rome", why: "You saved it in October.",
                kind: .travel, prompt: "Plan a weekend in Rome.", cron: nil, createdAt: .now
            )
        )
        XCTAssertEqual(row.icon, .globe)
        XCTAssertEqual(row.tint, .textSecondary)
        XCTAssertEqual(row.title, "A weekend in Rome")
    }
}
