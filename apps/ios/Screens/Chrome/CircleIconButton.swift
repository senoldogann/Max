import SwiftUI

/// A round glass button with one outline icon, for the screen chrome and the sheets.
struct CircleIconButton: View {

    /// The tap target, from the "Circular corner buttons" line of `docs/design.md`.
    private static let diameter: CGFloat = 44

    let icon: MaxIcon
    let label: String
    var action: () -> Void = {}
    var size: CGFloat = Self.diameter

    var body: some View {
        Button(action: action) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: size, height: size)
                .background(.ultraThinMaterial, in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}
