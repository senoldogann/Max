import Foundation
import XCTest
@testable import MaxKit

/// Task 567: a schedule's runs in its home chat, on the app side. The
/// wire fields decode openly, a scheduled event maps to the quiet line
/// instead of the owner's bubble, the chat list badges the one home
/// row, and a feed row or push names the run to scroll to. An older
/// engine sends none of the new fields and keeps today's behaviour.
final class ScheduleHomeChatTests: StaleLoadTestCase {

    private func decode<T: Decodable>(_ type: T.Type, from json: String) throws -> T {
        try JSONDecoder().decode(T.self, from: Data(json.utf8))
    }

    private func message(kind: String?) throws -> MessageOut {
        let kindField = kind.map { ",\"kind\":\"\($0)\"" } ?? ""
        return try decode(
            MessageOut.self,
            from: """
                {"id":"0123456789abcdef0123456789abcdef","conversation_id":"home-1",
                 "role":"user","text":"Morning summary",
                 "created_at":"2026-12-14T08:30:00Z","failure":null,
                 "run_id":"run-1"\(kindField)}
                """
        )
    }

    // MARK: - Decoding

    func testAScheduledEventKindDecodesAndMapsToTheEventLine() throws {
        let stored = try message(kind: "scheduled_event")
        XCTAssertEqual(stored.kind, .scheduledEvent)
        let mapped = try chatMessage(from: stored, locale: Locale(identifier: "en_US"))
        XCTAssertTrue(mapped.isScheduledEvent)
        XCTAssertEqual(mapped.runID, "run-1")
    }

    func testAnUnknownKindDecodesOpenlyAndReadsAsToday() throws {
        let stored = try message(kind: "a_value_from_the_future")
        XCTAssertEqual(stored.kind, .unknown("a_value_from_the_future"))
        XCTAssertTrue(stored.kind?.isUnknown == true)
        let mapped = try chatMessage(from: stored, locale: Locale(identifier: "en_US"))
        XCTAssertFalse(mapped.isScheduledEvent)
    }

    func testNoKindFromAnOlderEngineDecodesAsNoKind() throws {
        let stored = try message(kind: nil)
        XCTAssertNil(stored.kind)
        let mapped = try chatMessage(from: stored, locale: Locale(identifier: "en_US"))
        XCTAssertFalse(mapped.isScheduledEvent)
    }

    func testAScheduleCarriesItsHomeChatAndAnOlderOneDecodesWithout() throws {
        let row = """
            {"id":"s1","goal_id":null,"prompt":"Morning summary","kind":"cron",
             "cron":"30 8 * * *","run_at":null,"timezone":"Europe/Helsinki",
             "needs_desktop":false,"approval_mode":"ask_risky",
             "provider":"claude-subscription","enabled":true,"last_slot":null,
             "created_at":"2026-12-10T03:30:15Z","conversation_id":"home-1"}
            """
        XCTAssertEqual(try decode(Schedule.self, from: row).conversationID, "home-1")
        let older = row.replacingOccurrences(of: ",\"conversation_id\":\"home-1\"", with: "")
        XCTAssertNil(try decode(Schedule.self, from: older).conversationID)
    }

    func testTheFeatureIsReadFromTheVersionList() throws {
        let info = try decode(
            VersionOut.self,
            from: """
                {"api_version":3,"engine_version":"0.1.0","chat_queue":true,
                 "features":["message_edit","schedule_home_chat"]}
                """
        )
        XCTAssertTrue(info.supports(.scheduleHomeChat))
        let older = try decode(
            VersionOut.self,
            from: """
                {"api_version":3,"engine_version":"0.1.0","chat_queue":true,
                 "features":["message_edit"]}
                """
        )
        XCTAssertFalse(older.supports(.scheduleHomeChat))
    }

    // MARK: - The event line's words

    private var utcCalendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    private func eventMessage(text: String, at date: String) throws -> ChatMessage {
        var mapped = ChatMessage(
            id: UUID(), role: .owner, text: text, date: try isoDate(date), failure: nil
        )
        mapped.messageKind = .scheduledEvent
        return mapped
    }

    func testTheEventLineNamesThePromptAndTheTimeToday() throws {
        let message = try eventMessage(text: "Sabah özeti", at: "2026-12-14T08:30:00Z")
        let now = try isoDate("2026-12-14T12:00:00Z")
        XCTAssertEqual(
            scheduledEventText(
                message, calendar: utcCalendar, locale: Locale(identifier: "tr"), now: now
            ),
            "Sabah özeti · 8:30"
        )
        XCTAssertEqual(
            scheduledEventText(
                message, calendar: utcCalendar, locale: Locale(identifier: "en_GB"), now: now
            ),
            "Sabah özeti · 8:30"
        )
    }

    func testTheEventLineKeepsOnlyTheFirstLineAndNamesTheDayBeforeToday() throws {
        let message = try eventMessage(
            text: "Morning summary\nThen the calendar", at: "2026-12-13T08:30:00Z"
        )
        let now = try isoDate("2026-12-14T12:00:00Z")
        XCTAssertEqual(
            scheduledEventText(
                message, calendar: utcCalendar, locale: Locale(identifier: "en_GB"), now: now
            ),
            "Morning summary · Yesterday 8:30"
        )
    }

    // MARK: - The chat list

    private func conversation(_ id: String, origin: ConversationOrigin) -> ConversationOut {
        ConversationOut(
            id: id, title: "Morning summary", createdAt: "2026-12-10T09:00:00Z",
            displayTitle: "Morning summary", lastMessageAt: "2026-12-14T08:30:00Z",
            preview: "Done", approvalMode: nil, origin: origin, titleKind: .literal
        )
    }

    func testTheHomeChatShowsOnceWithItsBadgeOnlyBehindTheFeature() {
        let conversations = [
            conversation("home-1", origin: .scheduled),
            conversation("home-1", origin: .scheduled),
            conversation("chat-1", origin: .chat),
        ]
        let rows = sideChatRows(
            from: conversations, excluding: nil, locale: Locale(identifier: "en_US"),
            scheduleHomeChat: true
        )
        XCTAssertEqual(rows.map(\.id), ["chat-1", "home-1"])
        XCTAssertEqual(rows.first { $0.id == "home-1" }?.isScheduleHome, true)
        XCTAssertEqual(rows.first { $0.id == "chat-1" }?.isScheduleHome, false)
        // An older engine: no badge, as today.
        let older = sideChatRows(
            from: conversations, excluding: nil, locale: Locale(identifier: "en_US")
        )
        XCTAssertTrue(older.allSatisfy { !$0.isScheduleHome })
    }

    // MARK: - Scrolling to a run

    func testTheRunToScrollToIsTheTurnThatRunAppended() throws {
        var event = try eventMessage(text: "Morning summary", at: "2026-12-14T08:30:00Z")
        event.runID = "run-1"
        let reply = ChatMessage(
            id: UUID(), role: .assistant, text: "Done",
            date: try isoDate("2026-12-14T08:31:00Z"), failure: nil
        )
        XCTAssertEqual(scheduledRunMessageID(in: [event, reply], runID: "run-1"), event.id)
        XCTAssertNil(scheduledRunMessageID(in: [event, reply], runID: "run-2"))
        XCTAssertNil(scheduledRunMessageID(in: [event, reply], runID: nil))
        XCTAssertNil(scheduledRunMessageID(in: [event, reply], runID: ""))
    }

    /// Tasks 914 and 951, found by the owner's external review:
    /// reopening the chat already on screen from the library
    /// always asks to move — to the carrying message when named
    /// and held, to the end when the target names none or one
    /// the transcript does not hold — and the request count
    /// advances each time, so the screen moves. A plain reopen
    /// asks for nothing and does not jump.
    func testLibraryGoToChatAlwaysAsksToMoveTheOpenChat() async throws {
        let (session, _) = try makeSession()
        func reopen(_ target: LibraryChatTarget?) async throws {
            let opening = Task {
                await session.open(conversationID: "A", libraryTarget: target)
            }
            try await answerMode("A")
            try await answerMessages("A")
            await opening.value
        }
        func target(_ messageID: String?) -> LibraryChatTarget {
            LibraryChatTarget(conversationID: "A", messageID: messageID)
        }
        // The held transcript's one message, hex a×32 (StaleLoadTestCase).
        let carrying = try XCTUnwrap(
            UUID(uuidString: "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"))
        try await reopen(target(String(repeating: "a", count: 32)))
        XCTAssertEqual(session.scrollIntent, .message(carrying))
        try await reopen(target(nil))
        XCTAssertEqual(session.scrollIntent, .end)
        try await reopen(target(String(repeating: "b", count: 32)))
        XCTAssertEqual(session.scrollIntent, .end)
        XCTAssertEqual(session.scrollRequestCount, 3)
        try await reopen(nil)
        XCTAssertNil(session.scrollIntent)
        XCTAssertEqual(session.scrollRequestCount, 3)
    }
}
