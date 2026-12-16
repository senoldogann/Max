import Foundation
import XCTest
@testable import MaxKit

/// The pure rules behind the Mac command palette: recents for an empty
/// query, the ranking of the engine's matches for a typed one, and the
/// wrapping keyboard selection.
final class CommandPaletteTests: XCTestCase {

    // MARK: - Recents

    func testAnEmptyQueryListsTheNewestChatsFirst() {
        let rows = commandPaletteRows(
            chats: [chat("old", at: 100), chat("new", at: 300), chat("mid", at: 200)],
            query: "  ", locale: english
        )
        XCTAssertEqual(rows.map(\.id), ["new", "mid", "old"])
    }

    func testRecentsAreCappedAndUndatedChatsComeLast() {
        let dated = (0..<CommandPalette.recentLimit + 2).map {
            chat("chat-\($0)", at: TimeInterval($0))
        }
        let rows = commandPaletteRows(
            chats: dated + [chat("undated", at: nil)], query: "", locale: english
        )
        XCTAssertEqual(rows.count, CommandPalette.recentLimit)
        XCTAssertEqual(rows.first?.id, "chat-\(CommandPalette.recentLimit + 1)")
        XCTAssertFalse(rows.contains { $0.id == "undated" })
    }

    /// The drawer's order (`sideChatRows`): a pinned chat stays on top
    /// of the recents however old it is, so the cap cannot push it out
    /// the way the removed panel never did.
    func testAPinnedOlderChatLeadsTheRecentsAndSurvivesTheCap() {
        let newer = (0..<CommandPalette.recentLimit).map {
            chat("newer-\($0)", at: TimeInterval(100 + $0))
        }
        let rows = commandPaletteRows(
            chats: newer + [chat("pinned", at: 1, pinned: true)],
            query: "", locale: english
        )
        XCTAssertEqual(rows.count, CommandPalette.recentLimit)
        XCTAssertEqual(rows.first?.id, "pinned")
    }

    /// Task 856: "Show all chats" lifts both caps in place.
    func testAnExplicitLimitLiftsTheCaps() {
        let chats = (0..<CommandPalette.resultLimit + 3).map {
            chat("chat-\($0)", title: "Maple \($0)", at: TimeInterval($0))
        }
        XCTAssertEqual(
            commandPaletteRows(chats: chats, query: "", locale: english, limit: .max).count,
            chats.count
        )
        XCTAssertEqual(
            commandPaletteRows(chats: chats, query: "maple", locale: english, limit: .max).count,
            chats.count
        )
    }

    // MARK: - Ranking

    func testTitleMatchesOutrankPreviewAndEngineOnlyMatches() {
        let rows = commandPaletteRows(
            chats: [
                chat("engine", title: "Rota", preview: "Send the report", at: 400),
                chat("preview", title: "Rota", preview: "The maple report", at: 300),
                chat("contains", title: "The maple tree", at: 200),
                chat("prefix", title: "Maple syrup", at: 100),
            ],
            query: "maple", locale: english
        )
        // The engine matched every row, in text the row may not show, so
        // none is dropped; the shown text only decides the order.
        XCTAssertEqual(rows.map(\.id), ["prefix", "contains", "preview", "engine"])
    }

    func testTheNewestChatWinsInsideOneRank() {
        let rows = commandPaletteRows(
            chats: [
                chat("older", title: "Maple one", at: 100),
                chat("newer", title: "Maple two", at: 200),
            ],
            query: "maple", locale: english
        )
        XCTAssertEqual(rows.map(\.id), ["newer", "older"])
    }

    /// Pinned leads inside one rank, never across ranks: a pinned
    /// preview match still sits below an unpinned title match.
    func testAPinnedOlderChatLeadsInsideOneRankOnly() {
        let rows = commandPaletteRows(
            chats: [
                chat("newer", title: "Maple two", at: 300),
                chat("pinned", title: "Maple one", at: 100, pinned: true),
                chat("pinned-preview", title: "Rota", preview: "The maple report",
                     at: 400, pinned: true),
            ],
            query: "maple", locale: english
        )
        XCTAssertEqual(rows.map(\.id), ["pinned", "newer", "pinned-preview"])
    }

    func testMatchingFoldsCaseAndDiacritics() {
        let rows = commandPaletteRows(
            chats: [
                chat("accented", title: "Café notes", at: 100),
                chat("plain", title: "Cafeine", at: 200),
            ],
            query: "CAFE", locale: english
        )
        // Both titles start with the folded query, so the newest wins.
        XCTAssertEqual(rows.map(\.id), ["plain", "accented"])
    }

    func testResultsAreCapped() {
        let chats = (0..<CommandPalette.resultLimit + 3).map {
            chat("chat-\($0)", title: "Maple \($0)", at: TimeInterval($0))
        }
        let rows = commandPaletteRows(chats: chats, query: "maple", locale: english)
        XCTAssertEqual(rows.count, CommandPalette.resultLimit)
    }

    // MARK: - Selection

    func testTheSelectionWrapsAtBothEnds() {
        XCTAssertEqual(commandPaletteMovedSelection(0, by: -1, rowCount: 3), 2)
        XCTAssertEqual(commandPaletteMovedSelection(2, by: 1, rowCount: 3), 0)
        XCTAssertEqual(commandPaletteMovedSelection(1, by: 1, rowCount: 3), 2)
    }

    func testASelectionPastTheRowsIsPulledBackIntoRange() {
        XCTAssertEqual(commandPaletteMovedSelection(9, by: 0, rowCount: 3), 2)
        XCTAssertEqual(commandPaletteMovedSelection(-2, by: 0, rowCount: 3), 0)
        XCTAssertEqual(commandPaletteMovedSelection(2, by: 1, rowCount: 0), 0)
    }

    // MARK: - Fixtures

    private var english: Locale { Locale(identifier: "en_US") }

    private func chat(
        _ id: String, title: String? = nil, preview: String? = nil, at seconds: TimeInterval?,
        pinned: Bool = false
    ) -> DrawerSideChat {
        var chat = DrawerSideChat(
            id: id, title: title ?? id, preview: preview,
            activityAt: seconds.map { Date(timeIntervalSince1970: $0) }
        )
        chat.pinned = pinned
        return chat
    }
}
