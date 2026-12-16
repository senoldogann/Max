import XCTest

@testable import MaxKitCore

/// What a card's picture slot draws (task 882). Found by the owner: cards
/// in chat drew the site's initial letter. The order is the item's own
/// picture, the site's icon, then an outline icon for the card's kind;
/// no state of the slot draws a letter.
final class CardPictureContentTests: XCTestCase {
    private let shop = URL(string: "https://shop.example/p/1")!

    func testALargePictureFillsTheSlot() {
        let content = CardPictureContent(
            hasImage: true, load: .loaded(width: 512, height: 384), kind: .product)
        XCTAssertEqual(content, .photo)
    }

    func testAnIconSizedPictureIsTheSiteIcon() {
        let content = CardPictureContent(
            hasImage: true, load: .loaded(width: 180, height: 180), kind: .link)
        XCTAssertEqual(content, .siteIcon)
    }

    func testNoImageOrAFailedLoadDrawsTheKindIcon() {
        XCTAssertEqual(
            CardPictureContent(hasImage: false, load: .pending, kind: .product), .kindIcon(.product))
        XCTAssertEqual(
            CardPictureContent(hasImage: true, load: .unavailable, kind: .place), .kindIcon(.place))
    }

    func testAPendingLoadWaitsOnTheEmptySlot() {
        XCTAssertEqual(CardPictureContent(hasImage: true, load: .pending, kind: .link), .waiting)
    }

    func testAPriceMakesAProduct() {
        XCTAssertEqual(CardKind(price: "$49", originalPrice: nil, url: shop), .product)
        XCTAssertEqual(CardKind(price: "", originalPrice: "$59", url: shop), .product)
    }

    func testAMapLinkMakesAPlace() {
        let maps = [
            "https://maps.apple.com/?q=cafe",
            "https://www.google.com/maps/place/Cafe",
            "https://maps.google.de/?q=x",
            "https://maps.app.goo.gl/abc",
            "https://www.openstreetmap.org/node/1",
        ]
        for address in maps {
            XCTAssertEqual(
                CardKind(price: "", originalPrice: nil, url: URL(string: address)!), .place, address)
        }
    }

    func testAnyOtherPageIsALink() {
        XCTAssertEqual(CardKind(price: "", originalPrice: nil, url: shop), .link)
        let search = URL(string: "https://www.google.com/search?q=maps")!
        XCTAssertEqual(CardKind(price: "", originalPrice: nil, url: search), .link)
    }

    func testACardsKindComesFromItsOwnFields() {
        let card = RichCard(
            id: "c", title: "Shoe", subtitle: "Shop", price: "€90", url: shop)
        XCTAssertEqual(card.kind, .product)
    }
}

/// Task 894, from dot's audit of #1041: `CardPicture` kept the prior
/// card's image while a new key loaded and published a fetch's result
/// without checking its key, so a reused view in a lazy rail could
/// draw one card's picture on another.
final class CardPictureSlotTests: XCTestCase {
    func testANewKeyClearsThePreviousCardsPicture() {
        var slot = CardPictureSlot<String>()
        slot.begin(key: "a|true")
        XCTAssertTrue(
            slot.publish("a-image", load: .loaded(width: 512, height: 384), for: "a|true"))
        slot.begin(key: "b|true")
        XCTAssertNil(slot.picture)
        XCTAssertEqual(slot.load, .pending)
    }

    func testAnotherKeyDrawsNothingBeforeTheNewLoadBegins() {
        var slot = CardPictureSlot<String>()
        slot.begin(key: "a|true")
        slot.publish("a-image", load: .loaded(width: 512, height: 384), for: "a|true")
        // The view already shows card B, its load has not begun yet:
        // B draws the waiting slot, never A's picture.
        XCTAssertNil(slot.picture(for: "b|true"))
        XCTAssertEqual(slot.load(for: "b|true"), .pending)
        XCTAssertEqual(slot.picture(for: "a|true"), "a-image")
    }

    func testTheSameKeyKeepsItsPicture() {
        var slot = CardPictureSlot<String>()
        slot.begin(key: "a|true")
        slot.publish("a-image", load: .loaded(width: 512, height: 384), for: "a|true")
        slot.begin(key: "a|true")
        XCTAssertEqual(slot.picture, "a-image")
        XCTAssertEqual(slot.load, .loaded(width: 512, height: 384))
    }

    func testAStaleRefusalLeavesTheCurrentLoadAlone() {
        var slot = CardPictureSlot<String>()
        slot.begin(key: "a|true")
        slot.begin(key: "b|true")
        slot.markUnavailable(key: "a|true")
        XCTAssertEqual(slot.load, .pending)
        slot.markUnavailable(key: "b|true")
        XCTAssertEqual(slot.load, .unavailable)
        XCTAssertNil(slot.picture)
    }

    /// The held response: load A starts, the slot switches to key B
    /// before A answers, then A's answer is released. B's slot must
    /// never show A's image; it stays pending for B's own answer.
    @MainActor
    func testAHeldResponseNeverPublishesOnTheNextKey() async {
        let box = SlotBox()
        let fetchA = Task { @MainActor in
            box.slot.begin(key: "a|true")
            let found = await withCheckedContinuation {
                (release: CheckedContinuation<String, Never>) in
                box.release = release
            }
            box.slot.publish(found, load: .loaded(width: 512, height: 384), for: "a|true")
        }
        // Wait until A's fetch is actually held, not merely started.
        var yields = 0
        while box.release == nil, yields < 1_000 {
            await Task.yield()
            yields += 1
        }
        guard box.release != nil else {
            XCTFail("load A never reached its held response")
            fetchA.cancel()
            return
        }

        box.slot.begin(key: "b|true")
        box.release?.resume(returning: "a-image")
        box.release = nil
        await fetchA.value

        XCTAssertNil(box.slot.picture)
        XCTAssertEqual(box.slot.load, .pending)
        XCTAssertFalse(
            box.slot.publish("a-image", load: .loaded(width: 512, height: 384), for: "a|true"))
        XCTAssertNil(box.slot.picture(for: "a|true"))
        XCTAssertEqual(box.slot.load(for: "a|true"), .pending)

        XCTAssertTrue(
            box.slot.publish("b-image", load: .loaded(width: 512, height: 384), for: "b|true"))
        XCTAssertEqual(box.slot.picture, "b-image")
    }

    @MainActor
    private final class SlotBox {
        var slot = CardPictureSlot<String>()
        var release: CheckedContinuation<String, Never>?
    }
}
