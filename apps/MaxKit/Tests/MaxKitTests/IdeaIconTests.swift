import XCTest
@testable import MaxKit

/// Task 596: every idea kind the engine contract names (`IdeaOut.kind` in
/// `engine/openapi.json`: `chat` and `schedule`) draws its own glyph, and a
/// kind this build does not know keeps the neutral one. The review of PR 534
/// found the app had invented five kinds the engine never sends; these tests
/// pin the mapping to the contract. They read the mapping, not the words on
/// screen.
final class IdeaIconTests: XCTestCase {

    func testEveryKnownKindHasItsGlyph() {
        XCTAssertEqual(ideaIcon(.chat), .chat)
        XCTAssertEqual(ideaIcon(.schedule), .clockThree)
    }

    func testAnUnknownKindKeepsTheNeutralGlyph() {
        let future: IdeaKind = .unknown("a_value_from_the_future")
        XCTAssertEqual(ideaIcon(future), .more)
        let row = ideaRowModel(
            Idea(
                id: "idea-0", title: "t", why: "w", kind: future, prompt: "p", cron: nil,
                createdAt: .now
            )
        )
        XCTAssertEqual(row.ink, .textSecondary)
        XCTAssertNil(row.statusDot)
    }

    func testOnlyTheScheduleKindCarriesTheStatusBlueDot() {
        func row(_ kind: IdeaKind) -> IdeaRowModel {
            ideaRowModel(
                Idea(
                    id: "idea-x", title: "t", why: "w", kind: kind, prompt: "p", cron: nil,
                    createdAt: .now
                )
            )
        }
        XCTAssertEqual(row(.schedule).statusDot, .statusBlue)
        for kind: IdeaKind in [.chat, .unknown("future")] {
            XCTAssertNil(row(kind).statusDot, "\(kind)")
            XCTAssertEqual(row(kind).ink, .textSecondary, "\(kind)")
        }
    }

    func testOnlyTheContractKindsAreKnown() {
        XCTAssertEqual(IdeaKind(rawValue: "chat"), .chat)
        XCTAssertEqual(IdeaKind(rawValue: "schedule"), .schedule)
        for raw in ["goal", "goals", "tracking", "travel", "learning", "documents"] {
            XCTAssertEqual(IdeaKind(rawValue: raw), .unknown(raw), raw)
        }
    }

    func testEveryKindRoundTripsThroughTheWire() {
        let kinds: [IdeaKind] = [.chat, .schedule, .unknown("a_value_from_the_future")]
        for kind in kinds {
            XCTAssertEqual(IdeaKind(rawValue: kind.rawValue), kind)
        }
    }

    func testARowOfAnUnknownKindCarriesTheNeutralGlyph() {
        let row = ideaRowModel(
            Idea(
                id: "idea-1", title: "A weekend in Rome", why: "You saved it in October.",
                kind: .unknown("travel"), prompt: "Plan a weekend in Rome.", cron: nil,
                createdAt: .now
            )
        )
        XCTAssertEqual(row.icon, .more)
        XCTAssertEqual(row.ink, .textSecondary)
        XCTAssertNil(row.statusDot)
        XCTAssertEqual(row.title, "A weekend in Rome")
    }
}
