import SwiftUI

/// The live preview of Settings → Appearance: a small phone-shaped chat
/// built from the real components and tokens, so it moves with every
/// choice next to it.
///
/// The avatar is drawn at 60% of its header size to fit the mock phone;
/// the proportions between the sizes are the real ones. When the mode
/// pins light or dark, the preview resolves its tokens on that side even
/// while the device is on the other.
struct AppearancePreview: View {

    @Environment(AppearanceSettingsStore.self) private var store
    @Environment(\.colorScheme) private var systemScheme

    /// How much of the header avatar's diameter the mock phone shows.
    private static let avatarScale: CGFloat = 0.6

    var body: some View {
        phone
            .environment(\.colorScheme, previewScheme)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(localized("Preview")))
    }

    /// The scheme the preview resolves on: the pinned mode, else the device's.
    private var previewScheme: ColorScheme {
        MaxKit.colorScheme(for: store.settings.mode) ?? systemScheme
    }

    private var phone: some View {
        VStack(spacing: 12) {
            header
            messages
            composerMock
        }
        .padding(14)
        .frame(width: 260)
        .background(
            MaxTheme.ColorToken.background.color,
            in: RoundedRectangle(cornerRadius: 36, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: 36, style: .continuous)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .frame(maxWidth: .infinity)
    }

    private var header: some View {
        VStack(spacing: -MaxTheme.Spacing.namePillOverlap) {
            AvatarView(
                state: .idle,
                size: store.tokens.avatarDiameter * Self.avatarScale,
                background: store.tokens.avatarBackground.map { Color(pair: $0) }
            ) { _ in }
            HStack(spacing: 6) {
                MaxTheme.verbatim("Max", style: .namePill)
                Circle()
                    .fill(AvatarState.idle.accent.color)
                    .frame(width: 6, height: 6)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 5)
            .background(MaxTheme.ColorToken.surface.color, in: Capsule())
            .overlay {
                Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
        }
    }

    private var messages: some View {
        VStack(spacing: 8) {
            sampleBubble(.assistant, "Hi! What shall we do today?")
            sampleBubble(.owner, "Let's make Max mine.")
            sampleBubble(.assistant, "Pick a color and watch this chat change.")
            sampleBubble(.owner, "That one. Perfect.")
        }
    }

    private func sampleBubble(_ role: ChatMessage.Role, _ key: String.LocalizationValue) -> MessageBubble {
        MessageBubble(sample(role, key), isSpeakingReadAloud: false, onToggleReadAloud: { _ in })
    }

    private func sample(_ role: ChatMessage.Role, _ key: String.LocalizationValue) -> ChatMessage {
        ChatMessage(
            id: UUID(),
            role: role,
            text: String(localized: localized(key)),
            date: .now,
            failure: nil
        )
    }

    /// The composer's shape with the accent send button, not a live field.
    private var composerMock: some View {
        HStack(spacing: 10) {
            MaxIcon.plus.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            MaxTheme.text(localized("Message"), style: .body, color: .textTertiary)
            Spacer(minLength: 8)
            MaxIcon.send.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(Color(pair: store.tokens.onAccent))
                .frame(width: 36, height: 36)
                .background(Color(pair: store.tokens.accent), in: Circle())
        }
        .padding(.leading, MaxTheme.Spacing.screenMargin)
        .padding(.trailing, 6)
        .padding(.vertical, 6)
        .background(MaxTheme.ColorToken.surface.color, in: Capsule())
        .overlay {
            Capsule().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
    }
}
