import SwiftUI
import MaxKit

/// A round glass button with one outline icon, for the screen chrome and the sheets.
struct CircleIconButton: View {

    let icon: MaxIcon
    let label: String
    /// The circle's diameter: 56 pt in the screen chrome, 44 pt in the sheets and the drawer.
    let diameter: CGFloat
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: diameter, height: diameter)
                .background(.ultraThinMaterial, in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}
