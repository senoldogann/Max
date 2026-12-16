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
        XCTAssertNil(item.pictureID)
    }

    func testAFeedRowWithAPictureDecodesItsMediaID() throws {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"conversation_id\": \"chat-1\"",
            with: "\"conversation_id\": \"chat-1\", \"picture_id\": \"media-1\""
        )
        let item = try XCTUnwrap(
            try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8)).first
        )
        XCTAssertEqual(item.pictureID, "media-1")
    }

    /// Two-way version check: an old reader without `picture_id` still
    /// decodes a new answer carrying the field. The other direction is
    /// `testAFeedRowDecodes`, where this build reads an old answer with
    /// no field as nil.
    func testAnOldReaderStillDecodesANewPictureField() throws {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"conversation_id\": \"chat-1\"",
            with: "\"conversation_id\": \"chat-1\", \"picture_id\": \"media-1\""
        )
        let old = try XCTUnwrap(
            try JSONDecoder().decode([LegacyFeedItem].self, from: Data(json.utf8)).first
        )
        XCTAssertEqual(old.id, "run-1")
        XCTAssertEqual(old.scheduleID, "schedule-1")
        XCTAssertEqual(old.title, "Morning brief")
        XCTAssertEqual(old.summary, "Three things need you today.")
        XCTAssertEqual(old.status, "done")
        XCTAssertEqual(old.conversationID, "chat-1")
    }

    func testAFeedRowWithANullPictureDecodesNil() throws {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"conversation_id\": \"chat-1\"",
            with: "\"conversation_id\": \"chat-1\", \"picture_id\": null"
        )
        let item = try XCTUnwrap(
            try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8)).first
        )
        XCTAssertNil(item.pictureID)
    }

    func testAnUnknownFeedStatusDecodesAsUnknown() throws {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"done\"", with: "\"skipped\""
        )
        let items = try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8))
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(try XCTUnwrap(items.first).status, .unknown("skipped"))
    }

    func testAnUnknownFeedTitleKindDecodesAsUnknown() throws {
        let json = Self.feedJSON.replacingOccurrences(
            of: "\"title_kind\": \"prompt\"", with: "\"title_kind\": \"named\""
        )
        let items = try JSONDecoder().decode([FeedItem].self, from: Data(json.utf8))
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(try XCTUnwrap(items.first).titleKind, .unknown("named"))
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

    // MARK: - Feed prompt card (task 659)

    func testAStoredFeedPromptDecodesAndAnEmptyOneIsNil() throws {
        let stored = try JSONDecoder().decode(
            FeedPrompt.self,
            from: Data(#"{"prompt":"Morning news","updated_at":"2026-12-16T07:00:00+00:00"}"#.utf8)
        )
        XCTAssertEqual(stored.prompt, "Morning news")
        let empty = try JSONDecoder().decode(
            FeedPrompt.self, from: Data(#"{"prompt":null,"updated_at":null}"#.utf8)
        )
        XCTAssertNil(empty.prompt)
    }

    func testGenerateNeedsANonBlankDraftAndNothingInFlight() {
        XCTAssertTrue(feedCanGenerate(draft: "News", isSaving: false, isGenerating: false))
        XCTAssertFalse(feedCanGenerate(draft: "  ", isSaving: false, isGenerating: false))
        XCTAssertFalse(feedCanGenerate(draft: "News", isSaving: true, isGenerating: false))
        XCTAssertFalse(feedCanGenerate(draft: "News", isSaving: false, isGenerating: true))
    }

    // MARK: - Feed row model

    func testEachFeedStatusHasItsOwnStatusDot() {
        XCTAssertEqual(feedStatusDot(.done), .statusGreen)
        XCTAssertEqual(feedStatusDot(.failed), .destructive)
        XCTAssertEqual(feedStatusDot(.interrupted), .statusAmber)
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
                statusDot: .destructive,
                conversationID: "chat-1",
                runID: "run-1"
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

    func testAFeedRowCarriesItsPictureID() throws {
        let item = FeedItem(
            id: "run-1",
            scheduleID: "schedule-1",
            title: "Morning brief",
            titleKind: .prompt,
            summary: "Three things need you today.",
            status: .done,
            finishedAt: try isoDate("2026-12-10T07:00:00+00:00"),
            conversationID: "chat-1",
            pictureID: "media-1"
        )
        let row = feedRowModel(
            item,
            now: try isoDate("2026-12-10T07:30:00+00:00"),
            calendar: Self.utcCalendar,
            locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(row.pictureID, "media-1")
        XCTAssertEqual(feedRowThumbnail(for: row), .picture("media-1"))
    }

    func testAFeedRowWithoutAPictureKeepsItsGlyph() throws {
        let item = FeedItem(
            id: "run-1",
            scheduleID: "schedule-1",
            title: "Morning brief",
            titleKind: .prompt,
            summary: "Three things need you today.",
            status: .done,
            finishedAt: try isoDate("2026-12-10T07:00:00+00:00"),
            conversationID: "chat-1"
        )
        let row = feedRowModel(
            item,
            now: try isoDate("2026-12-10T07:30:00+00:00"),
            calendar: Self.utcCalendar,
            locale: Locale(identifier: "en_US")
        )
        XCTAssertNil(row.pictureID)
        XCTAssertEqual(feedRowThumbnail(for: row), .glyph)
        XCTAssertEqual(row.icon, .clock)
        XCTAssertEqual(row.statusDot, .statusGreen)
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

    func testIdeaEmojiIsOptionalOnTheWireAndSurvivesRowMapping() throws {
        for (field, expected) in [
            ("", nil),
            (#""emoji": null,"#, nil),
            (#""emoji": "👩🏽‍💻","#, "👩🏽‍💻"),
        ] as [(String, String?)] {
            let json = Self.chatIdeaJSON.replacingOccurrences(
                of: #""cron": null,"#, with: #""cron": null,"# + field
            )
            let ideas = try JSONDecoder().decode([Idea].self, from: Data(json.utf8))
            let idea = try XCTUnwrap(ideas.first)
            let row = ideaRowModel(idea)
            XCTAssertEqual(idea.emoji, expected)
            XCTAssertEqual(row.emoji, expected)
            XCTAssertEqual(row.icon, .chat)
            XCTAssertEqual(row.title, idea.title)
            XCTAssertEqual(row.subtitle, idea.why)
        }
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

    func testAnUnknownIdeaKindDecodesAsUnknown() throws {
        let json = Self.chatIdeaJSON.replacingOccurrences(
            of: "\"chat\"", with: "\"goal\""
        )
        let ideas = try JSONDecoder().decode([Idea].self, from: Data(json.utf8))
        XCTAssertEqual(try XCTUnwrap(ideas.first).kind, .unknown("goal"))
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
                ink: .textSecondary,
                statusDot: nil
            )
        )
    }

    func testAScheduleIdeaRowCarriesTheScheduleGlyphAndBlueDot() throws {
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
                ink: .textPrimary,
                statusDot: .statusBlue
            )
        )
    }

    // MARK: - Idea starter catalog

    func testStarterCatalogHasUniqueIDsAndAStarterInEveryCategory() {
        let categories = IdeaStarterCatalog.categories
        let starters = categories.flatMap(\.starters)
        XCTAssertFalse(categories.isEmpty)
        for category in categories {
            XCTAssertFalse(category.starters.isEmpty, "\(category.id) has no starters")
        }
        XCTAssertEqual(Set(categories.map(\.id)).count, categories.count)
        XCTAssertEqual(Set(starters.map(\.id)).count, starters.count)
    }

    // MARK: - Fixtures

    /// The feed item fields as an older app build read them, before task 909.
    private struct LegacyFeedItem: Decodable {
        let id: String
        let scheduleID: String
        let title: String
        let summary: String
        let status: String
        let conversationID: String

        enum CodingKeys: String, CodingKey {
            case id
            case scheduleID = "schedule_id"
            case title
            case summary
            case status
            case conversationID = "conversation_id"
        }
    }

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
