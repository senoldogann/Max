import SwiftUI

/// The measure of the Mac window's reading column.
public enum MaxReadableColumn {
    /// The widest the chat and the content pages get on the Mac, so text and
    /// its controls stay within one glance on a wide window.
    public static let width: CGFloat = MaxTheme.Spacing.chatColumnWidth
}

extension View {
    /// On macOS, centers the content in a column at most
    /// `MaxReadableColumn.width` wide; on iOS the screen is already that
    /// narrow, so nothing changes.
    ///
    /// Apply it to the content inside a scroll view, not to the scroll view,
    /// so the whole window still scrolls and the scroller stays at its edge.
    public func readableColumn() -> some View {
        #if os(macOS)
            frame(maxWidth: MaxReadableColumn.width).frame(maxWidth: .infinity)
        #else
            self
        #endif
    }
}
