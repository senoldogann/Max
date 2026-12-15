import SwiftUI

extension View {
    /// The raised `surface` look of the chrome circles, the composer, the
    /// drawer's search capsule and the sheet circles: one fill, a hairline
    /// border and the soft circle shadow from `docs/design/spacing.md`.
    ///
    /// The shadow is drawn by the shape itself, under the content. A shadow
    /// on the finished view would be cast by everything inside it, so the
    /// renderer would have to composite the icon or text field offscreen and
    /// blur that, again whenever the content changes. The fill is opaque, so
    /// the shape's shadow looks the same.
    /// - Parameters:
    ///   - shadowOpacity: The shadow's black opacity; the chrome circles'
    ///     by default, the Mac floating pills' softer one for the composer.
    ///   - shadowRadius: The shadow's blur radius, likewise.
    ///   - shadowY: The shadow's vertical offset, likewise.
    public func maxRaisedSurface<S: InsettableShape>(
        _ shape: S, fill: MaxTheme.ColorToken, border: MaxTheme.ColorToken,
        shadowOpacity: Double = MaxTheme.Shadow.circleOpacity,
        shadowRadius: CGFloat = MaxTheme.Shadow.circleRadius,
        shadowY: CGFloat = MaxTheme.Shadow.circleY
    ) -> some View {
        background {
            shape
                .fill(fill.color)
                .shadow(
                    color: .black.opacity(shadowOpacity),
                    radius: shadowRadius,
                    y: shadowY
                )
        }
        .overlay {
            shape
                .strokeBorder(border.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
    }
}
