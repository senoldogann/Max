import SwiftUI

/// The Mac page rows' shared treatment (`docs/mac-design.md`, "Content
/// pages"): a minimum height of `Spacing.macRowMinHeight` (28 pt, task
/// 670) and a soft `surfaceMuted` rounded fill behind the row while the
/// pointer is over it. The fill reaches 12 pt past the row's sides, into
/// the column margin, so the words do not sit on its edge; the layout
/// does not move. Every content-page row (Feed, Ideas, Activity, Goals,
/// Schedules) already applies this modifier, so the floor lands once
/// here instead of per screen. On iOS there is no pointer hover and
/// row heights stay the touch sizes, so rows are unchanged.
private struct MaxRowHover: ViewModifier {
    let wholeRow: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isHovered = false

    func body(content: Content) -> some View {
        #if os(macOS)
            content
                .frame(minHeight: MaxTheme.Spacing.macRowMinHeight)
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
    /// The Mac content-page row treatment: the 28 pt minimum height and
    /// the hover highlight under the pointer, plus the pointing hand over
    /// the whole row when `wholeRow` is set. A no-op on iOS.
    public func maxRowHover(wholeRow: Bool = false) -> some View {
        modifier(MaxRowHover(wholeRow: wholeRow))
    }
}
