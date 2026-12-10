import CoreGraphics

/// The drawer's measured sizes from the reference, next to the shared `MaxTheme` tokens.
///
/// Pure, so the app and the tests agree on the numbers. See `docs/design.md`, "Drawer (menu)".
public enum DrawerMetrics {

    /// How far the selected row's capsule reaches left of the row content, past the icon.
    public static let selectedHighlightLeadingOverhang: CGFloat = 10

    /// How far the selected row's capsule stops short of the row's right edge.
    public static let selectedHighlightTrailingInset: CGFloat = 12

    /// A row's touch height: its visual height, at least the smallest touch target.
    public static var rowTouchHeight: CGFloat {
        max(MaxTheme.Spacing.drawerRowHeight, MaxTheme.Spacing.minTouchTarget)
    }
}
