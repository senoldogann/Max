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
