import Foundation

/// A point on the screens, in AppKit's coordinates: the origin is the bottom
/// left of the main screen and y grows up.
public struct QuickAskPoint: Equatable, Sendable {
    public var x: Double
    public var y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

/// A size in points.
public struct QuickAskSize: Equatable, Sendable {
    public var width: Double
    public var height: Double

    public init(width: Double, height: Double) {
        self.width = width
        self.height = height
    }
}

/// A rectangle on the screens, in AppKit's coordinates.
public struct QuickAskRect: Equatable, Sendable {
    public var x: Double
    public var y: Double
    public var width: Double
    public var height: Double

    public init(x: Double, y: Double, width: Double, height: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }

    public var minX: Double { x }
    public var maxX: Double { x + width }
    public var minY: Double { y }
    public var maxY: Double { y + height }

    /// Whether `point` is inside. The far edges are outside, so two screens
    /// that touch never both hold the same point.
    public func contains(_ point: QuickAskPoint) -> Bool {
        point.x >= minX && point.x < maxX && point.y >= minY && point.y < maxY
    }
}

/// One screen: the whole display, and the part the menu bar and the Dock
/// leave to windows.
public struct QuickAskScreen: Equatable, Sendable {
    public var frame: QuickAskRect
    public var visibleFrame: QuickAskRect

    public init(frame: QuickAskRect, visibleFrame: QuickAskRect) {
        self.frame = frame
        self.visibleFrame = visibleFrame
    }
}

/// Where the quick-ask panel goes.
public enum QuickAskPlacement {
    /// The panel's size. The SwiftUI content and the window use the same
    /// numbers, so the placement math knows the size the panel opens at.
    public static let panelSize = QuickAskSize(width: 560, height: 168)
    /// The smallest distance the panel keeps from the screen's edges.
    public static let inset: Double = 24
}

/// The panel's frame on the screen holding the mouse, centred on that
/// screen's visible area and kept whole on it.
///
/// The screen holding the mouse wins; when the mouse is on no screen, which
/// happens just after a display is unplugged, the first screen is used. On a
/// screen too small for the panel the panel keeps its top-left corner inside
/// the inset and overflows to the right and the bottom: the one case that
/// cannot be avoided.
public func quickAskPanelFrame(
    screens: [QuickAskScreen],
    mouse: QuickAskPoint,
    panelSize: QuickAskSize = QuickAskPlacement.panelSize,
    inset: Double = QuickAskPlacement.inset
) -> QuickAskRect? {
    guard let screen = screens.first(where: { $0.frame.contains(mouse) }) ?? screens.first else {
        return nil
    }
    let visible = screen.visibleFrame
    return QuickAskRect(
        x: keptInside(
            centred: visible.minX + (visible.width - panelSize.width) / 2,
            lower: visible.minX + inset,
            upper: visible.maxX - inset - panelSize.width
        ),
        y: keptInside(
            centred: visible.minY + (visible.height - panelSize.height) / 2,
            lower: visible.minY + inset,
            upper: visible.maxY - inset - panelSize.height
        ),
        width: panelSize.width,
        height: panelSize.height
    )
}

/// `centred`, or the nearest bound when it falls outside. When the bounds
/// cross, the lower one wins, so the panel stays anchored at the top left.
private func keptInside(centred: Double, lower: Double, upper: Double) -> Double {
    guard upper >= lower else { return lower }
    return min(max(centred, lower), upper)
}
