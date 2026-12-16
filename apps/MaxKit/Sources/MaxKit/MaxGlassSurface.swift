import SwiftUI

/// Liquid Glass for pills, text actions, composers and segmented controls.
/// A standalone glyph, bubble, card, list row or sheet body never
/// wears glass.
///
/// Every floating control takes its glass from here, never hand-rolled in
/// a screen, so the material, the tint of the one primary action and the
/// accessibility fallback stay one decision. Neighbouring glass controls
/// sit in one `MaxGlassContainer`, so they blend and morph instead of
/// stacking separate pieces of glass.
///
/// Reduce Transparency and Increase Contrast fall back to the opaque
/// raised surface the chrome wore before glass: the
/// system glass already adapts, and the fallback keeps text and icons on
/// glass at the contrast the tokens were chosen for, in light and dark,
/// whatever scrolls underneath.
public enum MaxGlassDecision {

    /// Whether a floating control draws glass, or the opaque raised
    /// surface. Pure, so the tests cover it.
    public static func usesGlass(reduceTransparency: Bool, increaseContrast: Bool) -> Bool {
        !reduceTransparency && !increaseContrast
    }
}

/// One group of neighbouring glass controls: the drawer's footer, the
/// main chrome row, the Mac's floating pills. The container is what lets
/// the pieces blend and morph as one material.
public struct MaxGlassContainer<Content: View>: View {
    private let spacing: CGFloat
    private let content: Content

    public init(spacing: CGFloat = 8, @ViewBuilder content: () -> Content) {
        self.spacing = spacing
        self.content = content()
    }

    public var body: some View {
        GlassEffectContainer(spacing: spacing) {
            content
        }
    }
}

extension View {

    /// The glass dress of a floating control in `shape`: interactive
    /// regular glass, or the opaque `fill` with a hairline `border` while
    /// Reduce Transparency or Increase Contrast is on. A control that is
    /// not itself a button (the name pill, a segmented bar) passes
    /// `interactive: false`, so it does not react to touch it never takes.
    public func maxGlassSurface<S: InsettableShape>(
        _ shape: S,
        fill: MaxTheme.ColorToken = .surface,
        border: MaxTheme.ColorToken = .separator,
        interactive: Bool = true,
        fallbackShadow: Bool = true
    ) -> some View {
        modifier(
            MaxGlassSurfaceModifier(
                shape: shape, tint: nil, fallbackFill: fill.color,
                fallbackBorder: border.color, interactive: interactive,
                fallbackShadow: fallbackShadow
            )
        )
    }

    /// The glass dress of a round floating icon button: the chat's
    /// corner circles and its jump-to-end circle (task 901). One shared
    /// form, so every such circle wears the same glass as the tab bar
    /// and the composer, never a flat plate of its own.
    public func maxGlassCircle() -> some View {
        maxGlassSurface(Circle())
    }

    /// The one primary action's glass: regular glass tinted with the
    /// accent, so it reads as the screen's main action while the label
    /// keeps the ink chosen for that accent. The opaque fallback is the
    /// accent itself. This is the shared form of the system's prominent
    /// glass button, whose label color cannot follow the chat theme.
    public func maxProminentGlassSurface<S: InsettableShape>(
        _ shape: S, tint: Color, interactive: Bool = true
    ) -> some View {
        modifier(
            MaxGlassSurfaceModifier(
                shape: shape, tint: tint, fallbackFill: tint,
                fallbackBorder: nil, interactive: interactive, fallbackShadow: true
            )
        )
    }

    /// Glass over a picture, where the glyph must read on a bright page
    /// and a dark one: tinted dark glass, and the translucent dark circle
    /// it replaces as the opaque fallback.
    public func maxPictureGlassSurface<S: InsettableShape>(_ shape: S) -> some View {
        modifier(
            MaxGlassSurfaceModifier(
                shape: shape,
                tint: Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                fallbackFill: Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                fallbackBorder: nil, interactive: true, fallbackShadow: false
            )
        )
    }
}

private struct MaxGlassSurfaceModifier<S: InsettableShape>: ViewModifier {
    let shape: S
    let tint: Color?
    let fallbackFill: Color
    let fallbackBorder: Color?
    let interactive: Bool
    let fallbackShadow: Bool

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var colorSchemeContrast

    func body(content: Content) -> some View {
        if MaxGlassDecision.usesGlass(
            reduceTransparency: reduceTransparency,
            increaseContrast: colorSchemeContrast == .increased
        ) {
            content.glassEffect(glass, in: shape)
        } else {
            // The opaque fallback: one fill, a hairline border and the
            // soft circle shadow, drawn by the shape itself under the
            // content so the icon or field is never composited offscreen.
            content
                .background {
                    shape
                        .fill(fallbackFill)
                        .shadow(
                            color: .black.opacity(
                                fallbackShadow ? MaxTheme.Shadow.circleOpacity : 0
                            ),
                            radius: MaxTheme.Shadow.circleRadius,
                            y: MaxTheme.Shadow.circleY
                        )
                }
                .overlay {
                    if let fallbackBorder {
                        shape
                            .strokeBorder(fallbackBorder, lineWidth: 1)
                            .allowsHitTesting(false)
                    }
                }
        }
    }

    private var glass: Glass {
        var glass = Glass.regular
        if let tint {
            glass = glass.tint(tint)
        }
        if interactive {
            glass = glass.interactive()
        }
        return glass
    }
}
