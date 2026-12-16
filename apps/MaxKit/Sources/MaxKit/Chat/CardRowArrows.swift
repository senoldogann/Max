import SwiftUI

// The sideways row's edges, fade and Mac arrows, split out of
// `CardsBlock.swift` for the 400-line rule.

/// The sideways row's scroll edges: a side fades, and on the Mac its arrow
/// is enabled, only while the content has more to show that way.
struct CardRowScroll: Equatable {
    let atStart: Bool
    let atEnd: Bool
    let maxOffset: CGFloat
    /// Each fade's strength, in quarter steps so the row re-renders a
    /// handful of times per fade, not once per scroll frame.
    let leadingStrength: CGFloat
    let trailingStrength: CGFloat

    init(_ geometry: ScrollGeometry) {
        maxOffset = max(0, geometry.contentSize.width - geometry.containerSize.width)
        atStart = geometry.contentOffset.x <= 1
        atEnd = geometry.contentOffset.x >= maxOffset - 1
        leadingStrength = Self.strength(past: geometry.contentOffset.x)
        trailingStrength = Self.strength(past: maxOffset - geometry.contentOffset.x)
    }

    private static func strength(past distance: CGFloat) -> CGFloat {
        let raw = min(max(distance / CardRowMetrics.fadeWidth, 0), 1)
        return (raw * 4).rounded() / 4
    }
}

/// The row's soft edges (task 851): a mask that is clear at a fading side
/// and solid 24 pt in, so the next card dissolves instead of ending in a
/// hard vertical cut at the scroll view's bounds. The arrows overlay the
/// masked row, so they stay solid over the fade.
struct CardRowFadeMask: View {
    let fade: CardRowFade
    let rowWidth: CGFloat

    var body: some View {
        LinearGradient(
            stops: fade.stops(rowWidth: rowWidth).map {
                Gradient.Stop(color: .black.opacity($0.opacity), location: $0.location)
            },
            startPoint: .leading,
            endPoint: .trailing
        )
    }
}

#if os(macOS)
    /// The Mac row rests on whole cards (task 851): a trackpad scroll
    /// settles on the nearest whole-card offset, as the arrows already
    /// step. A custom behaviour rather than `viewAligned`, so the rest
    /// offsets are whole pitches from the start and agree with the
    /// arrows' `scrollPosition` anchor inside the side content margins.
    struct CardRowSnapBehavior: ScrollTargetBehavior {
        let pitch: CGFloat

        func updateTarget(_ target: inout ScrollTarget, context: TargetContext) {
            let maxOffset = context.contentSize.width - context.containerSize.width
            target.rect.origin.x = CardRowSnap.snapped(
                offset: target.rect.origin.x, pitch: pitch, maxOffset: maxOffset)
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
