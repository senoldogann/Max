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

/// The one surface a card inside the chat sits on (task 669): a `surface`
/// fill at the card radius with a `controlStroke` hairline, so a card on
/// the `assistantBubble` fill still reads as its own thing in both modes,
/// as the action and approval cards already did. A question's rows pass
/// the tighter radius and a dashed stroke: they ask rather than open.
/// `stroke: nil` keeps the bare fill the action and approval cards had.
public struct ChatCardSurface: ViewModifier {
    private let radius: CGFloat
    private let dashed: Bool
    private let hasStroke: Bool

    public init(
        radius: CGFloat = MaxTheme.Radius.card, dashed: Bool = false, stroke: Bool = true
    ) {
        self.radius = radius
        self.dashed = dashed
        self.hasStroke = stroke
    }

    public func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        return content
            .background(MaxTheme.ColorToken.surface.color, in: shape)
            .overlay {
                if hasStroke {
                    shape.stroke(
                        MaxTheme.ColorToken.controlStroke.color,
                        style: StrokeStyle(lineWidth: 1, dash: dashed ? [4] : [])
                    )
                    .allowsHitTesting(false)
                }
            }
            .contentShape(shape)
    }
}

extension View {
    /// Dresses a chat card in the shared `ChatCardSurface`.
    public func chatCardSurface(
        radius: CGFloat = MaxTheme.Radius.card, dashed: Bool = false, stroke: Bool = true
    ) -> some View {
        modifier(ChatCardSurface(radius: radius, dashed: dashed, stroke: stroke))
    }
}
