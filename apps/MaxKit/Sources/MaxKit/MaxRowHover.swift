import SwiftUI

/// The Mac page rows' hover highlight (`docs/mac-design.md`, "Content
/// pages"): a soft `surfaceMuted` rounded fill behind the row while the
/// pointer is over it. The fill reaches 12 pt past the row's sides, into
/// the column margin, so the words do not sit on its edge; the layout
/// does not move. On iOS there is no pointer hover, so rows are
/// unchanged.
private struct MaxRowHover: ViewModifier {
    let wholeRow: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isHovered = false

    func body(content: Content) -> some View {
        #if os(macOS)
            content
                .background {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(
                            isHovered
                                ? MaxTheme.ColorToken.surfaceMuted.color
                                : Color.clear
                        )
                        .padding(.horizontal, -12)
                }
                .onHover { isHovered = $0 }
                .maxPointerCursor(when: wholeRow)
                .animation(
                    reduceMotion ? nil : .easeOut(duration: 0.12), value: isHovered
                )
        #else
            content
        #endif
    }
}

extension View {
    /// Highlights the row under the pointer on the Mac; a no-op on iOS.
    public func maxRowHover(wholeRow: Bool = false) -> some View {
        modifier(MaxRowHover(wholeRow: wholeRow))
    }
}
