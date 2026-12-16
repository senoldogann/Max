import XCTest
@testable import MaxKit

final class PinnedChatsTests: XCTestCase {
    func testPinnedRowMovesAheadOfNewerChatFromAnOlderEngine() throws {
        let json = """
            [{"id":"new","created_at":"2026-12-15T11:00:00Z","origin":"chat","title_kind":"literal"},
             {"id":"old","created_at":"2026-12-15T10:00:00Z","origin":"chat","title_kind":"literal","pinned":true}]
            """
        let chats = try JSONDecoder().decode([ConversationOut].self, from: Data(json.utf8))
        let rows = sideChatRows(from: chats, excluding: nil, locale: Locale(identifier: "en_US"))
        XCTAssertEqual(rows.map(\.id), ["old", "new"])
        XCTAssertEqual(rows.first?.pinned, true)
        XCTAssertNil(rows.last?.pinned)
    }
}
