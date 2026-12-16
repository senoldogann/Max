import CoreGraphics
import Foundation

/// The swipe-to-delete rules of a drawer side chat row, pure so the
/// begin decision and the reveal threshold are tested without a screen.
public enum DrawerSwipe {

    /// The Delete action's width behind the row, and so the most the row
    /// gives up to it.
    public static let deleteButtonWidth: CGFloat = 88

    /// How many times faster sideways than up or down a pan must start to
    /// count as a swipe; anything steeper (about 34° or more) is the scroll.
    public static let horizontalBias: CGFloat = 1.5

    /// How long after a swipe ends the row's tap stays ignored. The row is a
    /// `Button`, and it still fires on the swipe's touch-up, which would open
    /// the chat and close the drawer before Delete can be tapped.
    public static let tapSuppressionAfterSwipe: TimeInterval = 0.4

    /// Whether a pan on a row becomes the swipe, decided once from its
    /// velocity as the finger first moves (task 790): mostly sideways,
    /// either way. A steeper pan fails at once and stays the scroll.
    public static func beginsSwipe(velocity: CGSize) -> Bool {
        velocity.width != 0 && abs(velocity.width) > abs(velocity.height) * horizontalBias
    }

    /// Where a sideways flick would carry the row: its width plus the
    /// distance UIKit's normal deceleration (0.998 per ms) adds to its
    /// velocity, so a quick flick settles as far as it was thrown.
    public static func projectedWidth(width: CGFloat, velocity: CGFloat) -> CGFloat {
        let rate: CGFloat = 0.998
        return width + velocity / 1000 * rate / (1 - rate)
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
