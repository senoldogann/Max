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
