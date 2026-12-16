import Foundation
import XCTest
@testable import MaxKit

final class EngineMessageCopyTests: XCTestCase {
    private let tr = Locale(identifier: "tr")
    private let en = Locale(identifier: "en_US")

    func testIdeasBubblesAndPreviewFollowTheLanguage() throws {
        for (kind, role, raw, turkish) in [
            ("ideas_prompt", "user", "Generate ideas", "Fikir üret"),
            ("ideas_ready", "assistant", "Ideas are ready to review.", "Fikirler incelemeye hazır."),
        ] {
            let item = try message(role: role, text: raw, kind: kind)
            XCTAssertEqual(try chatMessage(from: item, locale: tr).text, turkish)
            XCTAssertEqual(try chatMessage(from: item, locale: en).text, raw)
            let row = try conversation(preview: raw, kind: kind)
            XCTAssertEqual(drawerSideChat(from: row, locale: tr).preview, role == "user" ? nil : turkish)
            XCTAssertEqual(drawerSideChat(from: row, locale: en).preview, role == "user" ? nil : raw)
        }
    }

    func testTidyPromptStaysShortAndCacheKeepsItsUntranslatedSource() throws {
        let wire = try message(role: "user", text: "Long internal instructions.", kind: "memory_tidy_prompt")
        let first = try chatMessage(from: wire, locale: tr)
        XCTAssertEqual(first.text, "Hafızayı düzenle")
        let cache = ChatCache(
            version: ChatCache.currentVersion, scope: "pairing", conversationID: "c",
            messages: [messageOut(from: first, conversationID: "c")], savedAt: first.date
        )
        let reopened = try decodeChatCache(encodeChatCache(cache))
        XCTAssertEqual(reopened.messages.first, wire)
        XCTAssertEqual(try chatMessage(from: XCTUnwrap(reopened.messages.first), locale: en).text, "Tidy up memory")
    }

    func testLiteralAndLaterIdenticalTextStaysLiteralWithoutAKind() throws {
        let item = try message(role: "user", text: "Generate ideas", kind: nil)
        XCTAssertEqual(try chatMessage(from: item, locale: tr).text, "Generate ideas")
        let row = try conversation(preview: "Generate ideas", kind: nil)
        XCTAssertEqual(drawerSideChat(from: row, locale: tr).preview, "Generate ideas")
    }

    func testUnknownMessageAndPreviewKindsShowTheStoredText() throws {
        let item = try message(role: "user", text: "Raw", kind: "future")
        XCTAssertEqual(try chatMessage(from: item, locale: tr).text, "Raw")
        let row = try conversation(preview: "Raw", kind: "future")
        XCTAssertEqual(drawerSideChat(from: row, locale: tr).preview, "Raw")
    }

    /// Task 684: the Mac inspector's "Bugün" activity row read
    /// "Fikir üret" over the raw English outcome. The row's second
    /// line and the run sheet now word the engine's fixed reply from
    /// the catalog, like the bubble and the chat-list preview.
    func testIdeasActivityOutcomeAndNarrativeFollowTheLanguage() throws {
        let item = try activity(kind: "ideas_ready")
        XCTAssertEqual(activitySecondaryText(for: item, locale: tr), "Fikirler incelemeye hazır.")
        XCTAssertEqual(activitySecondaryText(for: item, locale: en), "Ideas are ready to review.")
        XCTAssertEqual(activityOutcomeText(for: item, locale: tr), "Fikirler incelemeye hazır.")
        XCTAssertEqual(activityNarrativeText(for: item, locale: tr), "Fikirler incelemeye hazır.")
    }

    func testLiteralAndUnknownActivityOutcomesShowTheStoredText() throws {
        // The same sentence without a hint is model text, and an
        // unknown kind from a newer engine has no words of its own.
        for kind in [nil, "future"] as [String?] {
            let item = try activity(kind: kind)
            XCTAssertEqual(activitySecondaryText(for: item, locale: tr), "Ideas are ready to review.")
            XCTAssertEqual(activityNarrativeText(for: item, locale: tr), "Ideas are ready to review.")
        }
    }

    private func activity(kind: String?) throws -> ActivityItem {
        let hint = kind.map { ",\"outcome_kind\":\"\($0)\"" } ?? ""
        let wire = """
            [{"id":"run-1","conversation_id":"c","kind":"chat","title":"Generate ideas",
             "title_kind":"prompt","detail":"","icon":"chat","time":"2026-12-15T00:00:00Z",
             "approval_id":null,"state":"finished","approval_summary":null,
             "error_code":null,"error_detail":null,"engine_title_kind":"ideas","actions":[],
             "conversation_title":null,"is_main_chat":false,
             "outcome":"Ideas are ready to review.","narrative":"Ideas are ready to review."\(hint)}]
            """
        return try XCTUnwrap(JSONDecoder().decode([ActivityItem].self, from: Data(wire.utf8)).first)
    }

    private func message(role: String, text: String, kind: String?) throws -> MessageOut {
        let hint = kind.map { ",\"text_kind\":\"\($0)\"" } ?? ""
        let wire = """
            {"id":"0123456789abcdef0123456789abcdef","conversation_id":"c","role":"\(role)",
             "text":"\(text)","created_at":"2026-12-10T00:00:00.000Z"\(hint)}
            """
        return try JSONDecoder().decode(MessageOut.self, from: Data(wire.utf8))
    }

    private func conversation(preview: String, kind: String?) throws -> ConversationOut {
        let hint = kind.map { ",\"preview_kind\":\"\($0)\"" } ?? ""
        let wire = """
            {"id":"c","title":"Generate ideas","preview":"\(preview)","created_at":"2026-12-10T00:00:00Z",
             "origin":"chat","title_kind":"ideas"\(hint)}
            """
        return try JSONDecoder().decode(ConversationOut.self, from: Data(wire.utf8))
    }
}
