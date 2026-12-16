import CoreGraphics
import Foundation

/// The axis a drag on a drawer row was read as. Decided once, on the drag's
/// first reported movement, and kept until the finger lifts: a drag that
/// starts as the drawer's vertical scroll never turns into a swipe halfway.
public enum DrawerSwipeAxis: Equatable, Sendable {
    case undecided
    case horizontal
    case vertical
}

/// The swipe-to-delete rules of a drawer side chat row, pure so the
/// direction lock and the reveal threshold are tested without a screen.
public enum DrawerSwipe {

    /// The Delete action's width behind the row, and so the most the row
    /// gives up to it.
    public static let deleteButtonWidth: CGFloat = 88

    /// How many times wider than tall the first movement must be to count
    /// as a swipe; anything steeper (about 34° or more) is the scroll.
    public static let horizontalBias: CGFloat = 1.5

    /// How long after a swipe ends the row's tap stays ignored. The row is a
    /// `Button`, and it still fires on the swipe's touch-up, which would open
    /// the chat and close the drawer before Delete can be tapped.
    public static let tapSuppressionAfterSwipe: TimeInterval = 0.4

    /// Locks the axis on the first movement and keeps it afterwards.
    public static func axis(
        locked: DrawerSwipeAxis,
        translationWidth: CGFloat,
        translationHeight: CGFloat
    ) -> DrawerSwipeAxis {
        guard locked == .undecided else { return locked }
        return abs(translationWidth) > abs(translationHeight) * horizontalBias
            ? .horizontal : .vertical
    }

    /// A closed row takes only a leftward swipe. An open one can also close.
    public static func beginsSwipe(isRevealed: Bool, translation: CGSize) -> Bool {
        (isRevealed || translation.width < 0) && axis(
            locked: .undecided, translationWidth: translation.width, translationHeight: translation.height
        ) == .horizontal
    }

    /// Project the release with normal deceleration (0.998 per ms), so
    /// a flick counts. An interrupted swipe leaves the row as it was.
    public static func revealsDelete(isRevealed: Bool, end: HorizontalPanUpdate?) -> Bool {
        guard let end else { return isRevealed }
        let rate: CGFloat = 0.998
        let travel = end.velocity.width / 1000 * rate / (1 - rate)
        return revealsDelete(isRevealed: isRevealed, predictedWidth: end.translation.width + travel)
    }

    /// How much of the Delete action is revealed while dragging: from its
    /// resting place (revealed or not), never less than zero and never past
    /// the action's width.
    ///
    /// The row keeps its leading edge and gives up this width at its
    /// trailing end, so a swiped row's text is cut by its own line limit
    /// instead of being clipped at the left edge.
    public static func revealedWidth(isRevealed: Bool, dragWidth: CGFloat) -> CGFloat {
        let resting: CGFloat = isRevealed ? -deleteButtonWidth : 0
        return -min(0, max(-deleteButtonWidth, resting + dragWidth))
    }

    /// Whether Delete stays revealed when the finger lifts: where the drag
    /// would carry the row (its predicted end, so a flick counts) is past
    /// half the action's width. A slow drag predicts about where it stopped.
    public static func revealsDelete(isRevealed: Bool, predictedWidth: CGFloat) -> Bool {
        revealedWidth(isRevealed: isRevealed, dragWidth: predictedWidth) > deleteButtonWidth / 2
    }
}
