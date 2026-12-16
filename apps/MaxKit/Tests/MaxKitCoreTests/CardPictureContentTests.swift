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
