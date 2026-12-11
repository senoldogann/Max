import SwiftUI
import MaxKit

/// A round surface button with one outline icon, for the screen chrome and the sheets.
///
/// The circle is one layer: a `surface` fill, a hairline `separator` border and a soft shadow
/// cast by the circle itself, never by the icon on it.
/// No material, so no system glass capsule can show a second ring behind it.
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
                .maxRaisedSurface(Circle(), fill: .surface, border: .separator)
        }
        .buttonStyle(.plain)
        .frame(minWidth: MaxTheme.Spacing.minTouchTarget, minHeight: MaxTheme.Spacing.minTouchTarget)
        .accessibilityLabel(label)
    }
}
