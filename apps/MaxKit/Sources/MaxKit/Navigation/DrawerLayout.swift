import CoreGraphics
import SwiftUI

/// The drawer's geometry: its share of the screen, the live screen's slide and its corner radius.
///
/// Pure, so both apps and the tests agree on the numbers. See `docs/design.md`, "Drawer (menu)".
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

    /// The live screen's corner radius: rounded while the drawer is open, square when it is closed.
    public static func mainScreenCornerRadius(isDrawerOpen: Bool) -> CGFloat {
        isDrawerOpen ? openCornerRadius : 0
    }

    /// The black scrim's opacity over the live screen. Light mode keeps the light dim; dark mode
    /// dims harder, because a light dim over the black chat leaves it at full brightness.
    public static func scrimOpacity(for colorScheme: ColorScheme) -> Double {
        colorScheme == .dark ? MaxTheme.Shadow.scrimOpacityDark : MaxTheme.Shadow.scrimOpacityLight
    }
}

extension EnvironmentValues {
    /// True while the drawer covers the live screen. The screen's floating chrome (the top
    /// circles, the avatar and the composer) hides, so only the dimmed content strip shows.
    @Entry public var maxIsBehindDrawer = false
}
