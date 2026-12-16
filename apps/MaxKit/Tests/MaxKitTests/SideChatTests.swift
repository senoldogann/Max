import Foundation
import XCTest
@testable import MaxKit

/// The pure rules behind the drawer's side chat list: the row model, its order, the
/// title and preview fallbacks, and the query the search field sends.
final class SideChatTests: XCTestCase {

    // MARK: - Row model

    func testAnEmptyListHasNoRows() {
        XCTAssertEqual(sideChatRows(from: [], excluding: nil, locale: Locale(identifier: "en_US")), [])
    }

    func testTheOpenChatIsNotARow() {
        let rows = sideChatRows(from: [conversation("open"), conversation("other")], excluding: "open", locale: Locale(identifier: "en_US"))
        XCTAssertEqual(rows.map(\.id), ["other"])
    }

    func testIdeaRunsAreNotRows() {
        let rows = sideChatRows(
            from: [
                conversation("ideas", titleKind: .ideas),
                conversation("tidy", titleKind: .memoryTidy),
                conversation("chat"),
            ],
            excluding: nil, locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(Set(rows.map(\.id)), ["tidy", "chat"])
    }

    func testTheOpenChatIsMatchedByIDNotByTitle() {
        let rows = sideChatRows(
            from: [
                conversation("open", displayTitle: "Same title"),
                conversation("other", displayTitle: "Same title"),
            ],
            excluding: "open", locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(rows.map(\.id), ["other"])
    }

    func testTheEngineAnswerIsKeptWholeApartFromTheOpenChat() {
        // The engine matches the title and the message text, so its rows are not
        // filtered again on what the row shows.
        let rows = sideChatRows(
            from: [
                conversation("a", displayTitle: "Invoices"),
                conversation("b", displayTitle: "Rota", preview: "Send the report to Ada"),
            ],
            excluding: nil, locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(Set(rows.map(\.id)), ["a", "b"])
    }

    func testRowsRunNewestActivityFirst() {
        let rows = sideChatRows(
            from: [
                conversation("old", createdAt: "2026-12-09T09:00:00Z"),
                conversation("new", createdAt: "2026-12-10T09:00:00Z"),
                conversation("middle", createdAt: "2026-12-10T08:00:00Z"),
            ],
            excluding: nil, locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(rows.map(\.id), ["new", "middle", "old"])
    }

    func testTheLastMessageDateOrdersBeforeTheCreationDate() {
        let rows = sideChatRows(
            from: [
                conversation("created-late", createdAt: "2026-12-10T09:00:00Z"),
                conversation(
                    "talked-late",
                    createdAt: "2026-12-01T09:00:00Z",
                    lastMessageAt: "2026-12-10T10:00:00Z"
                ),
            ],
            excluding: nil, locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(rows.map(\.id), ["talked-late", "created-late"])
    }

    func testARowWithoutADateComesLast() {
        let rows = sideChatRows(
            from: [conversation("undated", createdAt: "not a date"), conversation("dated")],
            excluding: nil, locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(rows.map(\.id), ["dated", "undated"])
        XCTAssertNil(rows.last?.activityAt)
    }

    func testTheDisplayTitleWinsThenTheStoredTitleThenNewChat() {
        XCTAssertEqual(drawerSideChat(from: conversation("a", displayTitle: "Shown"), locale: Locale(identifier: "en_US")).title, "Shown")
        XCTAssertEqual(
            drawerSideChat(from: conversation("b", title: "Stored", displayTitle: nil), locale: Locale(identifier: "en_US")).title,
            "Stored"
        )
        XCTAssertEqual(drawerSideChat(from: conversation("c", title: nil), locale: Locale(identifier: "en_US")).title, "New chat")
        XCTAssertEqual(drawerSideChat(from: conversation("d", displayTitle: "  "), locale: Locale(identifier: "en_US")).title, "New chat")
    }

    func testAScheduledRowWithoutATitleReadsAsScheduledWork() {
        let turkish = Locale(identifier: "tr")
        let english = Locale(identifier: "en_US")
        XCTAssertEqual(
            drawerSideChat(
                from: conversation("s", origin: .scheduled), locale: turkish
            ).title,
            "Zamanlanmış iş"
        )
        XCTAssertEqual(
            drawerSideChat(
                from: conversation("s", origin: .scheduled), locale: english
            ).title,
            "Scheduled work"
        )
        XCTAssertEqual(
            drawerSideChat(
                from: conversation("c", origin: .chat), locale: turkish
            ).title,
            "Yeni sohbet"
        )
    }

    func testAStoredTitleWinsForAScheduledRowToo() {
        XCTAssertEqual(
            drawerSideChat(
                from: conversation("s", title: "Morning brief", origin: .scheduled),
                locale: Locale(identifier: "tr")
            ).title,
            "Morning brief"
        )
    }

    func testThePreviewIsOneLine() {
        let row = drawerSideChat(from: conversation("a", preview: "  First line\nsecond\tline  "), locale: Locale(identifier: "en_US"))
        XCTAssertEqual(row.preview, "First line second line")
    }

    /// Task 899: the inspector and drawer share the reply subtitle.
    func testMarkupInTheLastReplyDoesNotReachTheRow() {
        let chat = conversation("a", preview: "Bu, **büyük bir başlık**.")
        let row = drawerSideChat(from: chat, locale: Locale(identifier: "tr"))
        XCTAssertEqual(row.preview, "Bu, büyük bir başlık.")
    }

    func testAnEmptyPreviewIsNil() {
        XCTAssertNil(drawerSideChat(from: conversation("a", preview: " \n "), locale: Locale(identifier: "en_US")).preview)
        XCTAssertNil(drawerSideChat(from: conversation("b", preview: nil), locale: Locale(identifier: "en_US")).preview)
    }

    // MARK: - Search field

    func testTheQueryIsTrimmedAndKeepsTheTurkishText() {
        XCTAssertEqual(sideChatSearchQuery("  ada  "), "ada")
        XCTAssertEqual(sideChatSearchQuery("  İstanbul  "), "İstanbul")
        XCTAssertEqual(sideChatSearchQuery("FISTIK"), "FISTIK")
    }

    func testABlankQueryGoesOutAsNoQuery() {
        XCTAssertNil(sideChatSearchQuery(""))
        XCTAssertNil(sideChatSearchQuery(" \n "))
    }

    func testTheSearchWaitsABeatAfterTyping() {
        XCTAssertEqual(SideChatSearch.debounceMilliseconds, 250)
    }

    // MARK: - Decoding

    func testAConversationWithoutOptionalSummaryFieldsStillDecodes() throws {
        let json = #"{"id": "c1", "title": null, "created_at": "2026-12-10T09:00:00Z", "origin": "chat","title_kind":"literal"}"#
        let conversation = try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
        XCTAssertEqual(conversation.id, "c1")
        XCTAssertNil(conversation.displayTitle)
        XCTAssertNil(conversation.lastMessageAt)
        XCTAssertNil(conversation.preview)
        XCTAssertNil(conversation.approvalMode)
        XCTAssertEqual(drawerSideChat(from: conversation, locale: Locale(identifier: "en_US")).title, "New chat")
    }

    func testAConversationWithTheNewFieldsDecodes() throws {
        let json = #"""
            {"id": "c1", "title": "Plan", "created_at": "2026-12-10T09:00:00Z",
             "display_title": "Trip plan", "last_message_at": "2026-12-10T10:00:00Z",
             "preview": "Booked the train.", "approval_mode": "ask_risky", "origin": "scheduled","title_kind":"literal"}
            """#
        let conversation = try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
        XCTAssertEqual(conversation.displayTitle, "Trip plan")
        XCTAssertEqual(conversation.preview, "Booked the train.")
        XCTAssertEqual(conversation.approvalMode, "ask_risky")
        XCTAssertEqual(conversation.origin, .scheduled)
        XCTAssertEqual(
            drawerSideChat(from: conversation, locale: Locale(identifier: "en_US")).activityAt,
            ISO8601DateFormatter().date(from: "2026-12-10T10:00:00Z")
        )
    }

    // MARK: - Helpers

    private func conversation(
        _ id: String,
        title: String? = nil,
        createdAt: String = "2026-12-10T09:00:00Z",
        displayTitle: String? = nil,
        lastMessageAt: String? = nil,
        preview: String? = nil,
        approvalMode: String? = nil,
        origin: ConversationOrigin = .chat,
        titleKind: ConversationTitleKind = .literal
    ) -> ConversationOut {
        ConversationOut(
            id: id,
            title: title,
            createdAt: createdAt,
            displayTitle: displayTitle,
            lastMessageAt: lastMessageAt,
            preview: preview,
            approvalMode: approvalMode,
            origin: origin,
            titleKind: titleKind
        )
    }

    /// The fallback title's English copy, pinned in en_US.
    func testTheFallbackTitleIsEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("New chat", table: "Shared"), "New chat")
        XCTAssertEqual(englishString("Scheduled work", table: "Shared"), "Scheduled work")
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
