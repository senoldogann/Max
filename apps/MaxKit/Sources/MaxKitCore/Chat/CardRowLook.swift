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

/// What stands at the top of one card in the sideways row (task 683).
///
/// The owner saw a large grey box with the site's initial on every card
/// of a row where no card had a picture: half the card spent on nothing.
/// A card with no image has no picture area. When some card in the row
/// has an image, a card without one keeps the top area empty (the engine
/// sends no favicon for cards, so nothing stands there yet) and every
/// card in the row keeps the same height.
package enum CardPictureLook: Equatable, Sendable {
    /// The card's image area.
    case picture
    /// No image, but the row has one: the area stays, empty.
    case emptyTop
    /// No image anywhere in the row: compact text, no area at all.
    case none

    package init(hasImage: Bool, rowHasImage: Bool) {
        if hasImage {
            self = .picture
        } else if rowHasImage {
            self = .emptyTop
        } else {
            self = .none
        }
    }
}
