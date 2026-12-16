import CoreGraphics

/// The drawer's measured sizes from the reference, next to the shared `MaxTheme` tokens.
///
/// Pure, so the app and the tests agree on the numbers. See `docs/design/drawer.md`, "Drawer (menu)".
public enum DrawerMetrics {

    /// How far the selected row's capsule reaches left of the row content, past the icon.
    public static let selectedHighlightLeadingOverhang: CGFloat = 10

    /// How far the selected row's capsule reaches right of the row content, so it
    /// overhangs the label column by the same amount on both sides.
    public static let selectedHighlightTrailingOverhang: CGFloat = 10

    /// A row's touch height: its visual height, at least the smallest touch target.
    public static var rowTouchHeight: CGFloat {
        max(MaxTheme.Spacing.drawerRowHeight, MaxTheme.Spacing.minTouchTarget)
    }
}
