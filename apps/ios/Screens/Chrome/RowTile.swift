import SwiftUI
import MaxKit

/// The 56 pt illustration tile of a Feed or Ideas row: the glyph in its
/// tint on the muted surface.
struct RowTile: View {

    let icon: MaxIcon
    let tint: MaxTheme.ColorToken

    var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(tint.color)
            .frame(
                width: MaxTheme.Spacing.leadingAvatarSize,
                height: MaxTheme.Spacing.leadingAvatarSize
            )
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 16, style: .continuous)
            )
            .accessibilityHidden(true)
    }
}
