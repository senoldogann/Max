import Foundation

/// How one `cards` list draws (`docs/design/result-cards.md`, "Result cards").
///
/// v1 drew every card as a full-width row, one under another. A single card
/// keeps that row: it reads as one result, and a sideways row would hide it.
/// Two or more cards draw side by side in one horizontal row, so a product
/// list is scanned in place instead of stacking to the end of the screen.
package enum CardRowLook: Equatable, Sendable {
    /// One card, or none: the v1 full-width row.
    case singleRow
    /// Two or more cards: the sideways row, one card at a time.
    case slider

    package init(cardCount: Int) {
        self = cardCount >= 2 ? .slider : .singleRow
    }
}

/// What stands at the top of one card in the sideways row.
///
/// The owner saw a large grey box with the site's initial on every card
/// of a row where no card had a picture: half the card spent on nothing
/// (task 683). When some card in the row has a picture or a site icon,
/// every card keeps the picture area at the same height, and a card
/// without one draws its kind's outline icon there (task 882). When no
/// card has one, the row stays compact text cards, each with a small
/// kind icon above its title.
package enum CardPictureLook: Equatable, Sendable {
    /// The full picture area.
    case picture
    /// No image anywhere in the row: a small icon tile, no picture area.
    case compact

    package init(rowHasImage: Bool) {
        self = rowHasImage ? .picture : .compact
    }
}
