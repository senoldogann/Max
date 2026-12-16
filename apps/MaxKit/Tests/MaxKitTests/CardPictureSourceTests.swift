import Foundation
import XCTest

/// Task 882: the owner saw cards in chat draw the site's initial letter.
/// `RichCard` no longer has an initial, so no card view can draw one;
/// this guard keeps every card picture on the one shared `CardPicture`
/// (picture, site icon, kind icon) and keeps letters out of those views.
/// Task 890: the reply chip and quote thumbnails joined it — they drew
/// the initial longest, having neither a loader nor a kind.
final class CardPictureSourceTests: XCTestCase {
    private let cardViews = [
        "CardsBlock.swift", "CardDetailPage.swift", "CardPicture.swift",
        "ReplyChip.swift", "ReplyQuoteView.swift",
    ]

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

    /// Task 894: the slot's key rules only hold if the view wires
    /// them in — begin on fetch, publish through the slot, draw
    /// through the key gate, and drop a cancelled fetch at both ends.
    func testTheSharedViewWiresTheKeyRulesIn() throws {
        let picture = try source("CardPicture.swift")
        XCTAssertTrue(picture.contains("slot.begin(key: key)"))
        XCTAssertTrue(picture.contains("slot.publish("))
        XCTAssertTrue(picture.contains("slot.picture(for: loadKey)"))
        XCTAssertTrue(picture.contains("slot.load(for: loadKey)"))
        XCTAssertEqual(picture.components(separatedBy: "Task.isCancelled").count - 1, 2)
    }

    func testEveryCardPictureIsTheSharedView() throws {
        XCTAssertTrue(try source("CardsBlock.swift").contains("CardPicture(card: card"))
        XCTAssertTrue(try source("CardDetailPage.swift").contains("CardPicture(card: card"))
        // The reply thumbnail draws the quoted card's picture by id and
        // kind through the same view, so a photo shows in the chip.
        let chip = try source("ReplyChip.swift")
        XCTAssertTrue(chip.contains("CardPicture("))
        XCTAssertTrue(chip.contains("imageID: quote.imageID"))
        XCTAssertTrue(chip.contains("kind: quote.cardKind"))
    }
}
