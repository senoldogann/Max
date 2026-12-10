import Foundation
import XCTest
@testable import MaxKit

/// The pure rules behind the drawer's side chat list: the row model, its order, the
/// title and preview fallbacks, and the search key.
final class SideChatTests: XCTestCase {

    // MARK: - Row model

    func testAnEmptyListHasNoRows() {
        XCTAssertEqual(sideChatRows(from: [], excluding: nil, query: ""), [])
    }

    func testTheOpenChatIsNotARow() {
        let rows = sideChatRows(
            from: [conversation("open"), conversation("other")], excluding: "open", query: ""
        )
        XCTAssertEqual(rows.map(\.id), ["other"])
    }

    func testTheOpenChatIsMatchedByIDNotByTitle() {
        let rows = sideChatRows(
            from: [
                conversation("open", displayTitle: "Same title"),
                conversation("other", displayTitle: "Same title"),
            ],
            excluding: "open",
            query: ""
        )
        XCTAssertEqual(rows.map(\.id), ["other"])
    }

    func testRowsRunNewestActivityFirst() {
        let rows = sideChatRows(
            from: [
                conversation("old", createdAt: "2026-12-09T09:00:00Z"),
                conversation("new", createdAt: "2026-12-10T09:00:00Z"),
                conversation("middle", createdAt: "2026-12-10T08:00:00Z"),
            ],
            excluding: nil,
            query: ""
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
            excluding: nil,
            query: ""
        )
        XCTAssertEqual(rows.map(\.id), ["talked-late", "created-late"])
    }

    func testARowWithoutADateComesLast() {
        let rows = sideChatRows(
            from: [conversation("undated", createdAt: "not a date"), conversation("dated")],
            excluding: nil,
            query: ""
        )
        XCTAssertEqual(rows.map(\.id), ["dated", "undated"])
        XCTAssertNil(rows.last?.activityAt)
    }

    func testTheDisplayTitleWinsThenTheStoredTitleThenNewChat() {
        XCTAssertEqual(drawerSideChat(from: conversation("a", displayTitle: "Shown")).title, "Shown")
        XCTAssertEqual(
            drawerSideChat(from: conversation("b", title: "Stored", displayTitle: nil)).title,
            "Stored"
        )
        XCTAssertEqual(drawerSideChat(from: conversation("c", title: nil)).title, "New chat")
        XCTAssertEqual(drawerSideChat(from: conversation("d", displayTitle: "  ")).title, "New chat")
    }

    func testThePreviewIsOneLine() {
        let row = drawerSideChat(
            from: conversation("a", preview: "  First line\nsecond\tline  ")
        )
        XCTAssertEqual(row.preview, "First line second line")
    }

    func testAnEmptyPreviewIsNil() {
        XCTAssertNil(drawerSideChat(from: conversation("a", preview: " \n ")).preview)
        XCTAssertNil(drawerSideChat(from: conversation("b", preview: nil)).preview)
    }

    // MARK: - Search

    func testABlankQueryListsEveryRow() {
        let conversations = [conversation("a"), conversation("b")]
        XCTAssertEqual(sideChatRows(from: conversations, excluding: nil, query: "").count, 2)
        XCTAssertEqual(sideChatRows(from: conversations, excluding: nil, query: "   ").count, 2)
    }

    func testNoMatchGivesNoRows() {
        let rows = sideChatRows(
            from: [conversation("a", displayTitle: "Invoices")], excluding: nil, query: "photos"
        )
        XCTAssertEqual(rows, [])
    }

    func testSearchLooksAtTheTitleAndThePreview() {
        let conversations = [
            conversation("a", displayTitle: "Invoices", preview: "nothing here"),
            conversation("b", displayTitle: "Rota", preview: "Send the report to Ada"),
        ]
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "invoice").map(\.id), ["a"]
        )
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "REPORT").map(\.id), ["b"]
        )
    }

    func testSearchIgnoresCaseAndTurkishAccents() {
        let conversations = [
            conversation("a", displayTitle: "İstanbul gezisi"),
            conversation("b", displayTitle: "Fıstık alımı"),
            conversation("c", displayTitle: "Güneş paneli"),
        ]
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "istanbul").map(\.id), ["a"]
        )
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "İSTANBUL").map(\.id), ["a"]
        )
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "fistik").map(\.id), ["b"]
        )
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "FISTIK").map(\.id), ["b"]
        )
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "gunes").map(\.id), ["c"]
        )
        XCTAssertEqual(
            sideChatRows(from: conversations, excluding: nil, query: "GÜNEŞ").map(\.id), ["c"]
        )
    }

    func testTheSearchKeyFoldsTurkishIDotlessAndDotted() {
        XCTAssertEqual(sideChatSearchKey("I"), "i")
        XCTAssertEqual(sideChatSearchKey("ı"), "i")
        XCTAssertEqual(sideChatSearchKey("İ"), "i")
        XCTAssertEqual(sideChatSearchKey("ŞİMDİ"), "simdi")
    }

    func testTheQueryIsTrimmedAndBlankBecomesNil() {
        XCTAssertEqual(sideChatSearchQuery("  ada  "), "ada")
        XCTAssertNil(sideChatSearchQuery(""))
        XCTAssertNil(sideChatSearchQuery(" \n "))
    }

    func testTheSearchWaitsABeatAfterTyping() {
        XCTAssertEqual(SideChatSearch.debounceMilliseconds, 250)
    }

    // MARK: - Decoding

    func testAConversationWithoutTheNewFieldsStillDecodes() throws {
        let json = #"{"id": "c1", "title": null, "created_at": "2026-12-10T09:00:00Z"}"#
        let conversation = try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
        XCTAssertEqual(conversation.id, "c1")
        XCTAssertNil(conversation.displayTitle)
        XCTAssertNil(conversation.lastMessageAt)
        XCTAssertNil(conversation.preview)
        XCTAssertEqual(drawerSideChat(from: conversation).title, "New chat")
    }

    func testAConversationWithTheNewFieldsDecodes() throws {
        let json = #"""
            {"id": "c1", "title": "Plan", "created_at": "2026-12-10T09:00:00Z",
             "display_title": "Trip plan", "last_message_at": "2026-12-10T10:00:00Z",
             "preview": "Booked the train."}
            """#
        let conversation = try JSONDecoder().decode(ConversationOut.self, from: Data(json.utf8))
        XCTAssertEqual(conversation.displayTitle, "Trip plan")
        XCTAssertEqual(conversation.preview, "Booked the train.")
        XCTAssertEqual(
            drawerSideChat(from: conversation).activityAt,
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
        preview: String? = nil
    ) -> ConversationOut {
        ConversationOut(
            id: id,
            title: title,
            createdAt: createdAt,
            displayTitle: displayTitle,
            lastMessageAt: lastMessageAt,
            preview: preview
        )
    }
}
