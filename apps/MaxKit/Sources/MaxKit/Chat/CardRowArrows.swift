import SwiftUI

// The Mac sideways row's arrows, split out of `CardsBlock.swift` for the
// 400-line rule.

#if os(macOS)
    /// The sideways row's scroll edges: an arrow is enabled only while the
    /// content has more to show in that direction.
    struct CardRowScroll: Equatable {
        let atStart: Bool
        let atEnd: Bool
        let maxOffset: CGFloat

        init(_ geometry: ScrollGeometry) {
            maxOffset = max(0, geometry.contentSize.width - geometry.containerSize.width)
            atStart = geometry.contentOffset.x <= 1
            atEnd = geometry.contentOffset.x >= maxOffset - 1
        }
    }

    /// The Mac's sideways-row arrow: a plain chrome glyph that shows while the row
    /// is hovered or the arrow itself is focused, so the keyboard reveals it
    /// too. Disabled at either end, dimmed rather than gone.
    struct CardArrowButton: View {
        let icon: MaxIcon
        let label: String
        let enabled: Bool
        let hovering: Bool
        let action: () -> Void

        @FocusState private var focused: Bool

        var body: some View {
            Button(action: action) {
                icon.view(size: MaxTheme.Spacing.cardArrowIconSize)
                    .frame(
                        width: MaxTheme.Spacing.chromeButtonSize,
                        height: MaxTheme.Spacing.chromeButtonSize
                    )
            }
            .buttonStyle(MaxIconButtonStyle.chrome)
            .focusEffectDisabled()
            .overlay(alignment: .bottom) {
                Capsule().fill(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: 20, height: 2).opacity(focused ? 1 : 0).allowsHitTesting(false)
            }
            .disabled(!enabled)
            .focused($focused)
            .opacity(hovering || focused ? 1 : 0)
            .allowsHitTesting(hovering || focused)
            .accessibilityLabel(Text(label))
            .help(Text(label))
        }
    }
#endif
