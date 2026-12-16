import SwiftUI
import MaxKit

/// A plain outline icon with a full touch target, shared by chrome and sheets.
/// The main chrome's corner circles wear the shared glass circle
/// (`wearsGlass`, task 901); sheet and row circles stay bare.
struct CircleIconButton: View {

    let icon: MaxIcon
    let label: String
    /// The width and height of the tap area, not the glyph.
    let diameter: CGFloat
    var wearsGlass = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            CircleIconLabel(icon: icon, diameter: diameter, wearsGlass: wearsGlass)
        }
        .buttonStyle(MaxIconButtonStyle.chrome)
        .accessibilityLabel(label)
    }
}

/// Menu and button labels share one glyph size.
struct CircleIconLabel: View {
    let icon: MaxIcon
    let diameter: CGFloat
    var wearsGlass = false

    @ViewBuilder
    var body: some View {
        let label = icon.view(size: MaxIcon.renderedSize)
            .frame(width: diameter, height: diameter)
        if wearsGlass {
            label.maxGlassCircle()
        } else {
            label
        }
    }
}
