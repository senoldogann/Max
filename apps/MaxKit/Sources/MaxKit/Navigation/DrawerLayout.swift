import CoreGraphics
import SwiftUI

/// The drawer's geometry: its share of the screen, the live screen's slide and its corner radius.
///
/// Pure, so both apps and the tests agree on the numbers. See `docs/design/drawer.md`, "Drawer (menu)".
public enum DrawerLayout {

    /// The drawer covers this share of the screen width; the live screen shows at the right edge.
    public static let widthRatio: CGFloat = 0.84

    /// The live screen's corner radius while the drawer is open.
    public static let openCornerRadius: CGFloat = 24

    /// The drawer's width for a container, never negative.
    public static func drawerWidth(containerWidth: CGFloat) -> CGFloat {
        max(0, containerWidth) * widthRatio
    }

    /// How far the live screen slides to the right, the same distance as the drawer's width.
    public static func mainScreenOffset(containerWidth: CGFloat) -> CGFloat {
        drawerWidth(containerWidth: containerWidth)
    }

    /// The part of the live screen the drawer leaves in view, at the right edge: what the
    /// scrim's "Close the menu" element covers, so a tap on it does not land on a drawer row.
    public static func visibleStripWidth(containerWidth: CGFloat) -> CGFloat {
        max(0, containerWidth) - drawerWidth(containerWidth: containerWidth)
    }

    /// The live screen's corner radius: rounded while the drawer is open, square when it is closed.
    public static func mainScreenCornerRadius(isDrawerOpen: Bool) -> CGFloat {
        isDrawerOpen ? openCornerRadius : 0
    }

    /// The traits of the layer that holds the scrim, the screen's corners and the drawer: modal
    /// while the drawer is open, so VoiceOver reaches only the drawer and the scrim's "Close the
    /// menu" element, and nothing of the live screen behind them (task 301).
    ///
    /// The live screen is also hidden on its own. The modal trait is a second guard at the
    /// container: the in-app element walk showed only the drawer and the close element with or
    /// without it. XCTest's snapshot lists the hidden controls either way, so it cannot show the
    /// difference.
    public static func drawerLayerTraits(isDrawerOpen: Bool) -> AccessibilityTraits {
        isDrawerOpen ? .isModal : []
    }

    /// Out of the accessibility tree while the drawer is closed: the layer spans the screen (the
    /// corners are in it), and a container left there covers the live screen's controls for an
    /// accessibility hit test (task 301).
    public static func drawerLayerIsHidden(isDrawerOpen: Bool) -> Bool {
        !isDrawerOpen
    }

    /// The black scrim's opacity over the live screen. Light mode keeps the light dim; dark mode
    /// dims harder, because a light dim over the black chat leaves it at full brightness.
    public static func scrimOpacity(for colorScheme: ColorScheme) -> Double {
        colorScheme == .dark ? MaxTheme.Shadow.scrimOpacityDark : MaxTheme.Shadow.scrimOpacityLight
    }
}

extension EnvironmentValues {
    /// True while the drawer covers the live screen. The screen's floating chrome (the top
    /// circles, the avatar, the composer, the jump-to-end circle and the live mini player)
    /// hides, so only the dimmed content strip shows.
    @Entry public var maxIsBehindDrawer = false
}

/// Which of the live screen's floating controls an open drawer covers: the top
/// chrome (the menu circle, the avatar and the context circle), the name
/// pill's text, the composer, the chat's jump-to-end circle and the live mini
/// player (its root element with its caption, its fold and maximize buttons
/// and its folded pill).
///
/// A covered control keeps its place, so the screen never moves, but it leaves
/// the accessibility tree, so VoiceOver reaches only the drawer and the
/// scrim's "Close the menu" action (task 301). Each control is hidden at its
/// own leaf, not only with the container around it: a control that was just
/// used stayed in the tree under a hidden container (tasks 483 and 656). A
/// leaf whose parent already has a case reuses it (the avatar identity under
/// `topChrome`, the composer's trailing buttons under `composer`); the name
/// pill's text and the mini player's root and leaves each have their own
/// case. One rule for all of it: every control the drawer covers leaves the
/// accessibility tree. The rule is pure, so a test pins it without a screen.
public enum DrawerCoveredControl: String, CaseIterable, Sendable {
    case topChrome
    case namePillText
    case composer
    case jumpToEnd
    case liveMiniPlayer
    case liveMiniFold
    case liveMiniMaximize
    case liveMiniPill

    /// Whether this control is out of the accessibility tree.
    public func isCovered(drawerOpen: Bool) -> Bool {
        drawerOpen
    }

    /// Whether the composer keeps or takes the keyboard focus. A covered field
    /// that stayed first responder also stayed in the accessibility tree, so a
    /// covered composer never holds the keyboard.
    public static func keepsComposerFocus(drawerOpen: Bool) -> Bool {
        !drawerOpen
    }
}
