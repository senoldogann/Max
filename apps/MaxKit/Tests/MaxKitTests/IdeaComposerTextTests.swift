import Foundation
import XCTest
@testable import MaxKit

/// Tapping an idea puts a short prompt in the composer without sending it.
final class IdeaComposerTextTests: XCTestCase {

    // MARK: - The prompt built from an idea

    func testTheTitleAndTheWhyGoOnTwoLines() {
        let idea = Self.idea(title: "Sort the receipts folder", why: "It is growing.")
        XCTAssertEqual(ideaComposerText(idea), "Sort the receipts folder\nIt is growing.")
    }

    func testAnEmptyWhyLeavesTheTitleAlone() {
        XCTAssertEqual(ideaComposerText(Self.idea(title: "Weekly review", why: "  ")), "Weekly review")
    }

    func testAWhyThatRepeatsTheTitleIsLeftOut() {
        XCTAssertEqual(
            ideaComposerText(Self.idea(title: "Weekly review", why: "weekly review")), "Weekly review"
        )
    }

    func testAnEmptyTitleLeavesTheWhy() {
        XCTAssertEqual(ideaComposerText(Self.idea(title: "", why: "Plan the trip.")), "Plan the trip.")
    }

    func testSurroundingWhitespaceIsTrimmed() {
        XCTAssertEqual(
            ideaComposerText(Self.idea(title: "  Plan the trip \n", why: "\nYou fly Friday. ")),
            "Plan the trip\nYou fly Friday."
        )
    }

    // MARK: - Putting it in the composer

    func testAnEmptyDraftIsReplaced() {
        XCTAssertEqual(composerDraft(inserting: "Plan the trip", existingDraft: ""), "Plan the trip")
    }

    func testAWhitespaceOnlyDraftCountsAsEmpty() {
        XCTAssertEqual(composerDraft(inserting: "Plan the trip", existingDraft: " \n "), "Plan the trip")
    }

    func testATypedDraftIsKeptAndTheIdeaFollowsOnANewLine() {
        XCTAssertEqual(
            composerDraft(inserting: "Plan the trip", existingDraft: "Book a table"),
            "Book a table\nPlan the trip"
        )
    }

    func testTrailingNewlinesOfTheDraftAreNotDoubled() {
        XCTAssertEqual(
            composerDraft(inserting: "Plan the trip", existingDraft: "Book a table\n\n"),
            "Book a table\nPlan the trip"
        )
    }

    func testAnEmptyIdeaLeavesTheDraftAsItWas() {
        XCTAssertEqual(composerDraft(inserting: " ", existingDraft: "Book a table "), "Book a table ")
    }

    // MARK: - VoiceOver

    func testTheRowLabelReadsTheTitleThenTheWhy() {
        let row = ideaRowModel(Self.idea(title: "Weekly review", why: "Every Monday."))
        XCTAssertEqual(ideaAccessibilityLabel(row), "Weekly review. Every Monday.")
    }

    func testTheRowLabelIsTheTitleWhenThereIsNoWhy() {
        let row = ideaRowModel(Self.idea(title: "Weekly review", why: ""))
        XCTAssertEqual(ideaAccessibilityLabel(row), "Weekly review")
    }

    private static func idea(title: String, why: String) -> Idea {
        Idea(
            id: "idea-1", title: title, why: why, kind: .chat, prompt: "Do it.", cron: nil,
            createdAt: Date(timeIntervalSince1970: 0)
        )
    }
}
