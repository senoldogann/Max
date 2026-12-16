import SwiftUI

/// The rounded tile behind a Feed or Ideas row's glyph: the glyph in
/// its tint on the muted surface. One tile for both platforms — the
/// iPhone's 56 pt tile and the Mac page rows' 40 pt size of it
/// (`docs/mac-design.md` step 6) — so the two cannot drift apart.
public struct MaxRowTile: View {
    /// Which platform's size the tile draws at.
    public enum Size: Sendable {
        case phone  // 56 pt tile, 24 pt glyph, radius 16
        case mac  // 40 pt tile, 18 pt glyph, radius 12

        var tile: CGFloat { self == .phone ? MaxTheme.Spacing.leadingAvatarSize : 40 }
        var glyph: CGFloat {
            self == .phone ? MaxTheme.Spacing.rowIconSize : MaxTheme.Spacing.tileIconSize
        }
        var radius: CGFloat { self == .phone ? 16 : MaxTheme.Radius.rowHover }
    }

    private let icon: MaxIcon
    private let tint: MaxTheme.ColorToken
    private let size: Size

    public init(icon: MaxIcon, tint: MaxTheme.ColorToken, size: Size = .phone) {
        self.icon = icon
        self.tint = tint
        self.size = size
    }

    public var body: some View {
        icon.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: size.glyph, height: size.glyph)
            .foregroundStyle(tint.color)
            .frame(width: size.tile, height: size.tile)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: size.radius, style: .continuous)
            )
            .accessibilityHidden(true)
    }
}
