import Foundation
import XCTest

/// Task 882: the owner saw cards in chat draw the site's initial letter.
/// `RichCard` no longer has an initial, so no card view can draw one;
/// this guard keeps every card picture on the one shared `CardPicture`
/// (picture, site icon, kind icon) and keeps letters out of those views.
final class CardPictureSourceTests: XCTestCase {
    private let cardViews = ["CardsBlock.swift", "CardDetailPage.swift", "CardPicture.swift"]

    private func source(_ name: String) throws -> String {
        let chat = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/MaxKit/Chat")
        return try String(contentsOf: chat.appendingPathComponent(name), encoding: .utf8)
    }

    func testNoCardViewDrawsAnInitial() throws {
        for name in cardViews {
            XCTAssertFalse(try source(name).contains("initial"), "\(name) draws an initial")
        }
    }

    func testEveryCardPictureIsTheSharedView() throws {
        XCTAssertTrue(try source("CardsBlock.swift").contains("CardPicture(card: card"))
        XCTAssertTrue(try source("CardDetailPage.swift").contains("CardPicture(card: card"))
    }
}
