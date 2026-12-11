import SwiftUI

extension View {
    /// The raised `surface` look of the chrome circles, the composer, the
    /// drawer's search capsule and the sheet circles: one fill, a hairline
    /// border and the soft circle shadow from `docs/design.md`.
    ///
    /// The shadow is drawn by the shape itself, under the content. A shadow
    /// on the finished view would be cast by everything inside it, so the
    /// renderer would have to composite the icon or text field offscreen and
    /// blur that, again whenever the content changes. The fill is opaque, so
    /// the shape's shadow looks the same.
    public func maxRaisedSurface<S: InsettableShape>(
        _ shape: S, fill: MaxTheme.ColorToken, border: MaxTheme.ColorToken
    ) -> some View {
        background {
            shape
                .fill(fill.color)
                .shadow(
                    color: .black.opacity(MaxTheme.Shadow.circleOpacity),
                    radius: MaxTheme.Shadow.circleRadius,
                    y: MaxTheme.Shadow.circleY
                )
        }
        .overlay {
            shape
                .strokeBorder(border.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
    }
}
