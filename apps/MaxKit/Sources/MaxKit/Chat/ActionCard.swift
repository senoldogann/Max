import SwiftUI

/// A card inside the chat for something Max did: a connector added, a task scheduled.
///
/// `surface` card with a leading icon tile, a title, a caption and one full-width capsule button.
public struct ActionCard: View {

    private static let cardPadding: CGFloat = MaxTheme.Spacing.screenMargin

    private let icon: MaxIcon
    private let title: String
    private let caption: String
    private let actionTitle: LocalizedStringResource
    private let isDone: Bool
    private let action: () -> Void

    public init(
        icon: MaxIcon,
        title: String,
        caption: String,
        actionTitle: LocalizedStringResource,
        isDone: Bool,
        action: @escaping () -> Void
    ) {
        self.icon = icon
        self.title = title
        self.caption = caption
        self.actionTitle = actionTitle
        self.isDone = isDone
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
            ChatCardIcon(icon: icon)
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(title, style: .rowTitle)
                MaxTheme.verbatim(caption, style: .caption)
            }
        }
    }

    private var actionButton: some View {
        ChatCardButton(
            title: isDone ? localized("Done", table: "Shared") : actionTitle,
            fill: .surfaceMuted, ink: isDone ? .textTertiary : .textPrimary,
            action: action
        )
        .disabled(isDone)
    }
}
