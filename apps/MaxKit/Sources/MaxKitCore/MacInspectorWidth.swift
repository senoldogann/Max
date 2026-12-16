/// The Mac inspector's width rule (task 797): the owner drags the
/// panel's leading edge, and the width it may take is decided here, in
/// one pure function, so the drag, the stored value and the
/// accessibility adjustment can never disagree.
///
/// The panel rests at 420 pt, narrows to 280 pt, and widens to at most
/// 45% of the window while it pushes the column — never so far that
/// the chat column is squeezed under its 420 pt minimum. Below the
/// overlay breakpoint the panel floats over the column instead, so it
/// may widen until only the rail and a strip of scrim stay in sight;
/// the stored width itself is never rewritten by a narrow window, so
/// widening the window brings the owner's width back.
public enum MacInspectorWidth {
    /// The width the panel opens at before the owner drags it, and the
    /// width a double click on the handle returns to.
    public static let defaultWidth: Double = 420
    /// The narrowest the panel may be dragged.
    public static let minimumWidth: Double = 280
    /// One accessibility increment or decrement.
    public static let adjustmentStep: Double = 20
    /// Below this window width the panel overlays instead of pushing:
    /// the narrowest window where the default width still fits the
    /// 45% share (420 / 0.45), so crossing it never shrinks the panel.
    public static let overlayBreakpoint: Double = 934
    /// The chat column's floor while the panel pushes it.
    static let chatColumnMinimumWidth: Double = 420
    /// The widest share of the window the panel may push into.
    static let maximumWindowShare: Double = 0.45
    /// The scrim strip that stays clickable beside an overlay panel.
    static let overlayScrimWidth: Double = 120
}

/// The width the inspector actually shows for a proposed (stored or
/// dragged) width in a window of `windowWidth`, beside a rail of
/// `railWidth`. `overlays` is the root frame's narrow-window state.
public func clampedInspectorWidth(
    _ proposed: Double, windowWidth: Double, railWidth: Double, overlays: Bool
) -> Double {
    let widest =
        overlays
        ? windowWidth - railWidth - MacInspectorWidth.overlayScrimWidth
        : min(
            windowWidth * MacInspectorWidth.maximumWindowShare,
            windowWidth - railWidth - MacInspectorWidth.chatColumnMinimumWidth
        )
    return min(
        max(proposed, MacInspectorWidth.minimumWidth),
        max(MacInspectorWidth.minimumWidth, widest)
    )
}
