import SwiftUI

/// Settings: Appearance, the same screen on iOS and the Mac.
///
/// A live preview of the chat, then the chat theme swatches, the message
/// bubble style, the avatar's size and background, and the mode. Every
/// control writes the one `AppearanceSettingsStore`, so the preview, the
/// chat behind the sheet
/// and the Mac window recolor as the owner picks; nothing here keeps a
/// local copy of a choice.
///
/// The phone stacks the preview above grouped cards. The Mac keeps the
/// preview beside a grouped form, so it stays in view while the owner
/// picks, and stacks them only when the pane is too narrow for both.
public struct AppearanceSettingsScreen: View {

    @Environment(AppearanceSettingsStore.self) var store

    public init() {}

    public var body: some View {
        layout
            // UI tests find the screen by this, independent of the language.
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("appearance-settings")
    }

    // MARK: - Controls both layouts share

    /// The chat theme swatches, the quick choices. Picking one clears
    /// any custom bubble color, and while a custom color is in effect
    /// no swatch wears the selected ring.
    var chatThemeSwatches: some View {
        swatchRow(
            choices: MaxTheme.ChatSwatch.allCases,
            selected: store.settings.customBubbleColor == nil
                ? store.settings.chatTheme : nil,
            title: { $0.title },
            fill: { Color(pair: $0.bubble) },
            identifier: { "appearance-theme-\($0.rawValue)" }
        ) { swatch in
            store.settings.chatTheme = swatch
            store.settings.customBubbleColor = nil
        }
    }

    /// Any bubble color, from the system picker (task 906). It starts
    /// from the color in effect, so opening it never jumps; every pick
    /// writes the store at once and the preview and chat recolor, with
    /// the bubble text following by the contrast rule.
    var customBubbleColorPicker: some View {
        ColorPicker(
            selection: Binding(
                get: {
                    store.settings.customBubbleColor.map { Color(hex: $0) }
                        ?? Color(pair: store.settings.chatTheme.bubble)
                },
                set: { store.settings.customBubbleColor = $0.srgbHex }
            ),
            supportsOpacity: false
        ) {
            Text(localized("Custom bubble color", table: "Appearance"))
        }
        .accessibilityIdentifier("appearance-bubble-color-picker")
    }

    /// The message bubble styles as a segmented control (task 805): the
    /// phone stretches it the card's full width under its label, the Mac
    /// keeps it in a form row's trailing slot at a fixed width, its
    /// segments evenly divided with their labels centered. Each
    /// segment keeps an `appearance-message-bubbles-<raw>` identifier,
    /// so tests pick a style without reading its words.
    func messageBubblesSegmented(expands: Bool) -> some View {
        HStack(spacing: 2) {
            ForEach(MessageBubbleStyle.allCases, id: \.self) { style in
                Button {
                    store.settings.messageBubbles = style
                } label: {
                    MaxTheme.verbatim(style.title, style: .body)
                        .lineLimit(1)
                        .frame(maxWidth: .infinity)
                        .padding(.horizontal, 4)
                        .padding(.vertical, 6)
                        .background {
                            if store.settings.messageBubbles == style {
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .fill(MaxTheme.ColorToken.surface.color)
                                    .shadow(color: .black.opacity(0.12), radius: 4, y: 1)
                            }
                        }
                        .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(style.title)
                .accessibilityAddTraits(
                    store.settings.messageBubbles == style ? .isSelected : []
                )
                .accessibilityIdentifier("appearance-message-bubbles-\(style.rawValue)")
            }
        }
        .padding(2)
        .frame(width: expands ? nil : 252)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 10, style: .continuous)
        )
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("appearance-message-bubbles")
    }

    /// The avatar background swatches: System, or a disc in one swatch.
    var avatarBackgroundSwatches: some View {
        swatchRow(
            choices: AvatarBackgroundChoice.allCases,
            selected: store.settings.avatarBackground,
            title: { $0.title },
            fill: { choice in
                switch choice {
                case .system: return MaxTheme.ColorToken.surfaceMuted.color
                case .swatch(let swatch): return Color(pair: swatch.bubble)
                }
            },
            identifier: { "appearance-avatar-background-\($0.rawValue)" }
        ) { choice in
            store.settings.avatarBackground = choice
        }
    }

    /// The avatar sizes, as the items of a pop-up menu with a check on
    /// the current one.
    var avatarSizeItems: some View {
        ForEach(AvatarSizeChoice.allCases, id: \.self) { size in
            Button {
                store.settings.avatarSize = size
            } label: {
                HStack(spacing: 8) {
                    MaxTheme.verbatim(size.title, style: .body)
                    if size == store.settings.avatarSize {
                        MaxIcon.check.view(size: 16).accessibilityHidden(true)
                    }
                }
            }
        }
    }

    /// The System, Light and Dark rows, each with a check on the current one.
    var modeRows: some View {
        ForEach(AppearanceChoice.allCases, id: \.self) { choice in
            checkRow(title: choice.title, isSelected: store.settings.mode == choice) {
                store.settings.mode = choice
            }
            .accessibilityIdentifier("appearance-mode-\(choice.rawValue)")
            #if os(iOS)
            if choice != AppearanceChoice.allCases.last {
                AppearanceDivider()
            }
            #endif
        }
    }

    // MARK: - Pieces

    /// A horizontal row of color dots; the selected one wears a ring
    /// and a check (`docs/mac-design.md` step 7).
    private func swatchRow<Choice: Hashable>(
        choices: [Choice],
        selected: Choice?,
        title: @escaping (Choice) -> String,
        fill: @escaping (Choice) -> Color,
        identifier: @escaping (Choice) -> String,
        pick: @escaping (Choice) -> Void
    ) -> some View {
        ScrollView(.horizontal) {
            HStack(spacing: 12) {
                ForEach(choices, id: \.self) { choice in
                    swatch(
                        title: title(choice),
                        fill: fill(choice),
                        isSelected: choice == selected,
                        identifier: identifier(choice)
                    ) {
                        pick(choice)
                    }
                }
            }
            .padding(.vertical, AppearanceMetrics.swatchRowVertical)
            .padding(.horizontal, AppearanceMetrics.swatchRowHorizontal)
        }
        .scrollIndicators(.hidden)
    }

    private func swatch(
        title: String,
        fill: Color,
        isSelected: Bool,
        identifier: String,
        pick: @escaping () -> Void
    ) -> some View {
        Button(action: pick) {
            VStack(spacing: 6) {
                Circle()
                    .fill(fill)
                    .frame(width: AppearanceMetrics.swatchSize, height: AppearanceMetrics.swatchSize)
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
                    .overlay(alignment: .topTrailing) {
                        if isSelected {
                            MaxIcon.check.view(size: 10)
                                .foregroundStyle(MaxTheme.ColorToken.surface.color)
                                .frame(width: 16, height: 16)
                                .background(
                                    MaxTheme.ColorToken.textPrimary.color, in: Circle()
                                )
                                .accessibilityHidden(true)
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
        .maxPointerCursor()
        .accessibilityLabel(title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier(identifier)
    }

    /// One row with a trailing check on the current choice.
    private func checkRow(
        title: String,
        isSelected: Bool,
        pick: @escaping () -> Void
    ) -> some View {
        Button(action: pick) {
            HStack(spacing: 12) {
                MaxTheme.verbatim(title, style: .body)
                Spacer(minLength: 8)
                if isSelected {
                    MaxIcon.check.view(size: AppearanceMetrics.checkSize)
                        .foregroundStyle(Color(pair: store.tokens.accent))
                        .accessibilityHidden(true)
                }
            }
            .frame(minHeight: AppearanceMetrics.checkRowHeight)
            .padding(.horizontal, AppearanceMetrics.rowHorizontal)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .maxPointerCursor()
        .accessibilityLabel(title)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

/// The hairline between the rows of one phone card, inset 16 pt from both
/// edges as `docs/design/settings.md` asks, so it never runs to the card's edge.
struct AppearanceDivider: View {
    @Environment(\.displayScale) private var displayScale

    init() {}

    var body: some View {
        Rectangle()
            .fill(MaxTheme.ColorToken.separator.color)
            .frame(height: 1 / displayScale)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }
}

/// The measures that differ between the phone's cards and the Mac's form:
/// the form already insets its rows, and Mac rows are not touch targets.
enum AppearanceMetrics {
    #if os(macOS)
    static let rowHorizontal: CGFloat = 0
    static let checkRowHeight: CGFloat = 24
    static let swatchRowVertical: CGFloat = 4
    static let swatchRowHorizontal: CGFloat = 0
    static let swatchSize: CGFloat = 32
    static let checkSize: CGFloat = 16
    #else
    static let rowHorizontal: CGFloat = MaxTheme.Spacing.screenMargin
    static let checkRowHeight: CGFloat = MaxTheme.Spacing.settingsRowHeight
    static let swatchRowVertical: CGFloat = MaxTheme.Spacing.screenMargin
    static let swatchRowHorizontal: CGFloat = MaxTheme.Spacing.screenMargin
    static let swatchSize: CGFloat = 40
    static let checkSize: CGFloat = 20
    #endif
}
