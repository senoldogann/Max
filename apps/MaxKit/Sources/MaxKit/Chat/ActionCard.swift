import SwiftUI

/// A card inside the chat for something Max did: a connector added, a task scheduled.
///
/// `surface` card with a leading icon tile, a title, a caption and one full-width capsule button.
public struct ActionCard: View {

    /// The icon tile, from the "Row icon column" line of `docs/design.md`.
    private static let tileSize: CGFloat = MaxTheme.Spacing.rowIconColumn
    private static let cardPadding: CGFloat = MaxTheme.Spacing.screenMargin

    private let icon: MaxIcon
    private let title: String
    private let caption: String
    private let actionTitle: String
    private let action: () -> Void

    public init(
        icon: MaxIcon,
        title: String,
        caption: String,
        actionTitle: String,
        action: @escaping () -> Void
    ) {
        self.icon = icon
        self.title = title
        self.caption = caption
        self.actionTitle = actionTitle
        self.action = action
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: MaxTheme.Spacing.screenMargin) {
            header
            actionButton
        }
        .padding(Self.cardPadding)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private var header: some View {
        HStack(alignment: .top, spacing: 12) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: Self.tileSize, height: Self.tileSize)
                .background(
                    MaxTheme.ColorToken.surfaceMuted.color,
                    in: RoundedRectangle(cornerRadius: 12, style: .continuous)
                )
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.text(title, style: .rowTitle)
                MaxTheme.text(caption, style: .caption)
            }
        }
    }

    private var actionButton: some View {
        Button(action: action) {
            Text(actionTitle)
                .font(MaxTheme.TextStyle.body.font)
                .foregroundStyle(MaxTheme.ColorToken.userBubble.contrastingColor)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 10)
                .background(MaxTheme.ColorToken.userBubble.color, in: Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(actionTitle)
    }
}
