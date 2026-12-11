import SwiftUI

/// Settings: Appearance, the same screen on iOS and the Mac.
///
/// A live preview of the chat on top, then the chat theme swatches, the
/// avatar's size and background, and the mode. Every control writes the
/// one `AppearanceSettingsStore`, so the preview, the chat behind the
/// sheet and the Mac window recolor as the owner picks; nothing here
/// keeps a local copy of a choice.
public struct AppearanceSettingsScreen: View {

    @Environment(AppearanceSettingsStore.self) private var store

    public init() {}

    public var body: some View {
        ScrollView {
            VStack(spacing: MaxTheme.Spacing.sectionGap) {
                AppearancePreview()
                chatThemeSection
                avatarSection
                modeSection
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
        }
        .scrollIndicators(.hidden)
        .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
        // UI tests find the screen by this, independent of the language.
        .accessibilityIdentifier("appearance-settings")
    }

    // MARK: - Chat theme

    private var chatThemeSection: some View {
        section(localized("Chat theme")) {
            swatchRow(
                choices: MaxTheme.ChatSwatch.allCases,
                selected: store.settings.chatTheme,
                title: { $0.title },
                fill: { Color(pair: $0.bubble) }
            ) { swatch in
                store.settings.chatTheme = swatch
            }
        }
    }

    // MARK: - Avatar

    private var avatarSection: some View {
        section(localized("Avatar appearance")) {
            VStack(spacing: 0) {
                subheader(localized("Avatar size"))
                ForEach(AvatarSizeChoice.allCases, id: \.self) { size in
                    checkRow(
                        title: size.title,
                        icon: nil,
                        isSelected: store.settings.avatarSize == size
                    ) {
                        store.settings.avatarSize = size
                    }
                    divider
                }
                subheader(localized("Avatar background"))
                swatchRow(
                    choices: AvatarBackgroundChoice.allCases,
                    selected: store.settings.avatarBackground,
                    title: { $0.title },
                    fill: { choice in
                        switch choice {
                        case .system: return MaxTheme.ColorToken.surfaceMuted.color
                        case .swatch(let swatch): return Color(pair: swatch.bubble)
                        }
                    }
                ) { choice in
                    store.settings.avatarBackground = choice
                }
            }
        }
    }

    // MARK: - Mode

    private var modeSection: some View {
        section(localized("Mode")) {
            VStack(spacing: 0) {
                ForEach(AppearanceChoice.allCases, id: \.self) { choice in
                    checkRow(
                        title: choice.title,
                        icon: choice.icon,
                        isSelected: store.settings.mode == choice
                    ) {
                        store.settings.mode = choice
                    }
                    if choice != AppearanceChoice.allCases.last {
                        divider
                    }
                }
            }
        }
    }

    // MARK: - Pieces

    /// A section header over one `surface` card, as in `docs/design.md`.
    private func section<Content: View>(
        _ title: LocalizedStringResource,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            MaxTheme.text(title, style: .sectionHeader)
                .padding(.leading, MaxTheme.Spacing.screenMargin)
            content()
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                )
        }
    }

    private func subheader(_ title: LocalizedStringResource) -> some View {
        MaxTheme.text(title, style: .rowSubtitle)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, 14)
    }

    private var divider: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1)
            .padding(.leading, MaxTheme.Spacing.screenMargin)
    }

    /// A horizontal row of color swatches; the selected one wears a ring.
    private func swatchRow<Choice: Hashable>(
        choices: [Choice],
        selected: Choice,
        title: @escaping (Choice) -> String,
        fill: @escaping (Choice) -> Color,
        pick: @escaping (Choice) -> Void
    ) -> some View {
        ScrollView(.horizontal) {
            HStack(spacing: 12) {
                ForEach(choices, id: \.self) { choice in
                    swatch(
                        title: title(choice),
                        fill: fill(choice),
                        isSelected: choice == selected
                    ) {
                        pick(choice)
                    }
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
    }

    private func swatch(
        title: String,
        fill: Color,
        isSelected: Bool,
        pick: @escaping () -> Void
    ) -> some View {
        Button(action: pick) {
            VStack(spacing: 6) {
                Circle()
                    .fill(fill)
                    .frame(width: 40, height: 40)
                    .overlay {
                        Circle().strokeBorder(
                            MaxTheme.ColorToken.separator.color, lineWidth: 1
                        )
                    }
                    .padding(4)
                    .overlay {
                        if isSelected {
                            Circle().strokeBorder(
                                MaxTheme.ColorToken.textPrimary.color, lineWidth: 2.5
                            )
                        }
                    }
                // A long name ("Mürekkep") widens its column instead of truncating.
                MaxTheme.verbatim(title, style: .caption)
                    .lineLimit(1)
                    .fixedSize()
            }
            .frame(minWidth: 56)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    /// One 60 pt row with an optional leading icon and a trailing check
    /// on the current choice.
    private func checkRow(
        title: String,
        icon: MaxIcon?,
        isSelected: Bool,
        pick: @escaping () -> Void
    ) -> some View {
        Button(action: pick) {
            HStack(spacing: 12) {
                if let icon {
                    icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(
                            width: MaxTheme.Spacing.rowIconSize,
                            height: MaxTheme.Spacing.rowIconSize
                        )
                        .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                        .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                }
                MaxTheme.verbatim(title, style: .body)
                Spacer(minLength: 8)
                if isSelected {
                    MaxIcon.check.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 20, height: 20)
                        .foregroundStyle(Color(pair: store.tokens.accent))
                        .accessibilityHidden(true)
                }
            }
            .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

/// The live preview: a small phone-shaped chat built from the real
/// components and tokens, so it moves with every choice above it.
///
/// The avatar is drawn at 60% of its header size to fit the mock phone;
/// the proportions between the sizes are the real ones. When the mode
/// pins light or dark, the preview resolves its tokens on that side even
/// while the device is on the other.
private struct AppearancePreview: View {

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
        VStack(spacing: -8) {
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
            MessageBubble(sample(.assistant, "Hi! What shall we do today?"))
            MessageBubble(sample(.owner, "Let's make Max mine."))
            MessageBubble(sample(.assistant, "Pick a color and watch this chat change."))
            MessageBubble(sample(.owner, "That one. Perfect."))
        }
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
