import Foundation
import XCTest
@testable import MaxKit

final class FeedIdeasTests: XCTestCase {

    // MARK: - Reloading on appear

    func testAListReloadsOnAppearOnlyOnceStale() {
        let loaded = Date(timeIntervalSince1970: 1_767_000_000)
        XCTAssertTrue(needsReloadOnAppear(loadedAt: nil, now: loaded, maxAge: 60))
        XCTAssertFalse(needsReloadOnAppear(loadedAt: loaded, now: loaded.addingTimeInterval(59), maxAge: 60))
        XCTAssertTrue(needsReloadOnAppear(loadedAt: loaded, now: loaded.addingTimeInterval(60), maxAge: 60))
        XCTAssertTrue(needsReloadOnAppear(loadedAt: loaded, now: loaded.addingTimeInterval(-1), maxAge: 60))
    }

    // MARK: - Feed decoding

    func testAFeedRowDecodes() throws {
        let items = try JSONDecoder().decode(
            [FeedItem].self, from: Data(Self.feedJSON.utf8)
        )
        XCTAssertEqual(items.count, 1)
        let item = try XCTUnwrap(items.first)
        XCTAssertEqual(item.id, "run-1")
        XCTAssertEqual(item.scheduleID, "schedule-1")
        XCTAssertEqual(item.title, "Morning brief")
        XCTAssertEqual(item.titleKind, .prompt)
        XCTAssertEqual(item.summary, "Three things need you today.")
        XCTAssertEqual(item.status, .done)
        XCTAssertEqual(item.finishedAt, try isoDate("2026-12-10T07:00:00+00:00"))
        XCTAssertEqual(item.conversationID, "chat-1")
    }

    func testAnUnknownFeedStatusFailsWithAClearError() {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"done\"", with: "\"skipped\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? FeedMappingError, .unknownStatus("skipped"))
        }
    }

    func testAnUnknownFeedTitleKindFailsWithAClearError() {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"title_kind\": \"prompt\"", with: "\"title_kind\": \"named\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? FeedMappingError, .unknownTitleKind("named"))
            XCTAssertEqual(
                (error as? FeedMappingError)?.errorDescription,
                String(localized: "the feed returned an unknown title kind: \("named")", bundle: .module)
            )
        }
    }

    func testAFeedRowWithoutItsTitleKindFailsToDecode() {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"title_kind\": \"prompt\",", with: ""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertTrue(error is DecodingError)
        }
    }

    func testAnUnreadableFeedTimeFailsWithAClearError() {
        let json = Self.feedJSON.replacingOccurrences(
            of: "2026-12-10T07:00:00+00:00", with: "this morning"
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? FeedMappingError, .invalidDate("this morning"))
        }
    }

    // MARK: - Feed row model

    func testEachFeedStatusHasItsOwnTint() {
        XCTAssertEqual(feedStatusTint(.done), .statusGreen)
        XCTAssertEqual(feedStatusTint(.failed), .destructive)
        XCTAssertEqual(feedStatusTint(.interrupted), .badgeYellow)
    }

    func testAFailedFeedRowCarriesTheClockGlyphLocalizedSummaryAndRelativeTime() throws {
        let item = FeedItem(
            id: "run-1",
            scheduleID: "schedule-1",
            title: "Morning brief",
            titleKind: .prompt,
            summary: "Three things need you today.",
            status: .failed,
            finishedAt: try isoDate("2026-12-10T07:00:00+00:00"),
            conversationID: "chat-1"
        )
        let row = feedRowModel(
            item,
            now: try isoDate("2026-12-10T07:30:00+00:00"),
            calendar: Self.utcCalendar,
            locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(
            row,
            FeedRowModel(
                id: "run-1",
                title: "Morning brief",
                subtitle: "Max could not start this run.",
                meta: "30 min ago",
                icon: .clock,
                tint: .destructive,
                conversationID: "chat-1"
            )
        )
    }

    func testAFallbackFeedRowTitleIsLocalized() throws {
        let item = FeedItem(
            id: "run-1",
            scheduleID: "schedule-1",
            title: "Scheduled work",
            titleKind: .scheduled,
            summary: "Three things need you today.",
            status: .done,
            finishedAt: try isoDate("2026-12-10T07:00:00+00:00"),
            conversationID: "chat-1"
        )
        XCTAssertEqual(feedTitleText(for: item, locale: Locale(identifier: "tr")), "Zamanlanmış iş")
        XCTAssertEqual(feedTitleText(for: item, locale: Locale(identifier: "en_US")), "Scheduled work")
        let row = feedRowModel(
            item,
            now: try isoDate("2026-12-10T07:30:00+00:00"),
            calendar: Self.utcCalendar,
            locale: Locale(identifier: "tr")
        )
        XCTAssertEqual(row.title, "Zamanlanmış iş")
    }

    // MARK: - Idea decoding

    func testAChatIdeaDecodesWithoutACron() throws {
        let ideas = try JSONDecoder().decode(
            [Idea].self, from: Data(Self.chatIdeaJSON.utf8)
        )
        let idea = try XCTUnwrap(ideas.first)
        XCTAssertEqual(idea.kind, .chat)
        XCTAssertNil(idea.cron)
        XCTAssertEqual(idea.why, "Your receipts folder is growing.")
        XCTAssertEqual(idea.createdAt, try isoDate("2026-12-10T06:00:00.500000+00:00"))
    }

    func testAScheduleIdeaDecodesWithItsCron() throws {
        let json = Self.chatIdeaJSON
            .replacingOccurrences(of: "\"chat\"", with: "\"schedule\"")
            .replacingOccurrences(of: "\"cron\": null", with: "\"cron\": \"0 17 * * 5\"")
        let ideas = try JSONDecoder().decode([Idea].self, from: Data(json.utf8))
        let idea = try XCTUnwrap(ideas.first)
        XCTAssertEqual(idea.kind, .schedule)
        XCTAssertEqual(idea.cron, "0 17 * * 5")
    }

    func testAnUnknownIdeaKindFailsWithAClearError() {
        let json = Self.chatIdeaJSON.replacingOccurrences(
            of: "\"chat\"", with: "\"goal\""
        )
        XCTAssertThrowsError(
            try JSONDecoder().decode([Idea].self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? IdeaMappingError, .unknownKind("goal"))
        }
    }

    func testAnAcceptedChatIdeaDecodes() throws {
        let json = """
            {"kind": "chat", "conversation_id": "chat-1", "run_id": "run-1"}
            """
        let accepted = try JSONDecoder().decode(
            AcceptedIdea.self, from: Data(json.utf8)
        )
        XCTAssertEqual(accepted, .chat(conversationID: "chat-1", runID: "run-1"))
    }

    func testAnAcceptedScheduleIdeaDecodes() throws {
        let json = """
            {"kind": "schedule", "schedule_id": "schedule-1"}
            """
        let accepted = try JSONDecoder().decode(
            AcceptedIdea.self, from: Data(json.utf8)
        )
        XCTAssertEqual(accepted, .schedule(scheduleID: "schedule-1"))
    }

    func testAnUnknownAcceptedKindFailsWithAClearError() {
        let json = """
            {"kind": "goal", "goal_id": "goal-1"}
            """
        XCTAssertThrowsError(
            try JSONDecoder().decode(AcceptedIdea.self, from: Data(json.utf8))
        ) { error in
            XCTAssertEqual(error as? IdeaMappingError, .unknownKind("goal"))
        }
    }

    // MARK: - Idea row model

    func testAChatIdeaRowCarriesTheChatGlyphAndTheWhy() throws {
        let idea = Idea(
            id: "idea-1",
            title: "Sort the receipts folder",
            why: "Your receipts folder is growing.",
            kind: .chat,
            prompt: "Sort my receipts folder.",
            cron: nil,
            createdAt: try isoDate("2026-12-10T06:00:00+00:00")
        )
        XCTAssertEqual(
            ideaRowModel(idea),
            IdeaRowModel(
                id: "idea-1",
                title: "Sort the receipts folder",
                subtitle: "Your receipts folder is growing.",
                icon: .chat,
                tint: .textSecondary
            )
        )
    }

    func testAScheduleIdeaRowCarriesTheBlueScheduleGlyph() throws {
        let idea = Idea(
            id: "idea-2",
            title: "Weekly review",
            why: "A short look back every Monday.",
            kind: .schedule,
            prompt: "Review my week.",
            cron: "0 9 * * 1",
            createdAt: try isoDate("2026-12-10T06:00:00+00:00")
        )
        XCTAssertEqual(
            ideaRowModel(idea),
            IdeaRowModel(
                id: "idea-2",
                title: "Weekly review",
                subtitle: "A short look back every Monday.",
                icon: .clockThree,
                tint: .statusBlue
            )
        )
    }

    // MARK: - Fixtures

    private static var utcCalendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
        return calendar
    }

    private static let feedJSON = """
        [{
          "id": "run-1",
          "schedule_id": "schedule-1",
          "title": "Morning brief",
          "title_kind": "prompt",
          "summary": "Three things need you today.",
          "status": "done",
          "finished_at": "2026-12-10T07:00:00+00:00",
          "conversation_id": "chat-1"
        }]
        """

    private static let chatIdeaJSON = """
        [{
          "id": "idea-1",
          "title": "Sort the receipts folder",
          "why": "Your receipts folder is growing.",
          "kind": "chat",
          "prompt": "Sort my receipts folder.",
          "cron": null,
          "created_at": "2026-12-10T06:00:00.500000+00:00"
        }]
        """
}
