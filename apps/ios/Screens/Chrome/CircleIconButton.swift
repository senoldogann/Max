import SwiftUI
import MaxKit

/// A plain outline icon with a full touch target, shared by chrome and sheets.
struct CircleIconButton: View {

    let icon: MaxIcon
    let label: String
    /// The width and height of the tap area, not the glyph.
    let diameter: CGFloat
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            CircleIconLabel(icon: icon, diameter: diameter)
        }
        .buttonStyle(MaxIconButtonStyle.chrome)
        .accessibilityLabel(label)
    }
}

/// Menu and button labels share one glyph size.
struct CircleIconLabel: View {
    let icon: MaxIcon
    let diameter: CGFloat

    var body: some View {
        icon.view(size: MaxIcon.renderedSize)
            .frame(width: diameter, height: diameter)
    }
}
