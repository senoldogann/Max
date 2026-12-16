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

/// The drawer's swipe rules, pure so they are tested without a screen:
/// swipe to delete, and the edge pan that opens the drawer (task 927).
public enum DrawerSwipe {

    /// How close to the leading edge a touch must start to open the
    /// drawer; further right it belongs to the screen under it.
    public static let edgePanWidth: CGFloat = 20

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
        return revealsDelete(
            isRevealed: isRevealed,
            predictedWidth: end.translation.width + predictedTravel(velocityWidth: end.velocity.width)
        )
    }

    /// How far a release at this speed would still travel under normal
    /// deceleration (0.998 per ms): a flick counts toward the threshold.
    static func predictedTravel(velocityWidth: CGFloat) -> CGFloat {
        let rate: CGFloat = 0.998
        return velocityWidth / 1000 * rate / (1 - rate)
    }

    /// Whether a pan is the drawer's own (task 927): closed, only a
    /// rightward pan from the edge strip; open, only a leftward pan on
    /// the strip beside it. Clearly horizontal either way.
    public static func beginsEdgePan(
        isOpen: Bool, drawerWidth: CGFloat, pan: HorizontalPanUpdate
    ) -> Bool {
        guard drawerWidth > 0,
            axis(locked: .undecided, translationWidth: pan.translation.width,
                 translationHeight: pan.translation.height) == .horizontal
        else { return false }
        return isOpen
            ? pan.translation.width < 0 && pan.startX > drawerWidth
            : pan.translation.width > 0 && pan.startX <= edgePanWidth
    }

    /// How far out the drawer is while dragged: from its resting place,
    /// never less than shut and never past its own width.
    public static func edgePanOffset(
        isOpen: Bool, drawerWidth: CGFloat, translationWidth: CGFloat
    ) -> CGFloat {
        min(max((isOpen ? drawerWidth : 0) + translationWidth, 0), max(0, drawerWidth))
    }

    /// Whether the drawer rests open when the finger lifts: its
    /// predicted end is past a third of its width from where it started.
    public static func settlesOpen(
        isOpen: Bool, offset: CGFloat, velocityWidth: CGFloat, drawerWidth: CGFloat
    ) -> Bool {
        guard drawerWidth > 0 else { return isOpen }
        let predicted = offset + predictedTravel(velocityWidth: velocityWidth)
        return predicted > drawerWidth * (isOpen ? 2 : 1) / 3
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
