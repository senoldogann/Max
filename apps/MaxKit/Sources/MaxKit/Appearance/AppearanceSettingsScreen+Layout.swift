import SwiftUI

/// The two layouts of Settings → Appearance: the phone's cards and the
/// Mac's preview beside a grouped form.
extension AppearanceSettingsScreen {

    @ViewBuilder
    var layout: some View {
        #if os(macOS)
        macLayout
        #else
        phoneLayout
        #endif
    }

    // MARK: - Mac

    #if os(macOS)
    /// The preview stays beside the controls while the pane is wide
    /// enough; a narrow pane puts it at the top of the form instead.
    private var macLayout: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: 0) {
                ScrollView {
                    AppearancePreview()
                        .padding(24)
                }
                .scrollIndicators(.never)
                .frame(width: 308)
                Form {
                    macSections
                }
                .formStyle(.grouped)
                .frame(minWidth: 340, idealWidth: 340, maxWidth: .infinity)
            }
            Form {
                Section {
                    AppearancePreview()
                        .padding(.vertical, 8)
                }
                macSections
            }
            .formStyle(.grouped)
        }
    }

    /// The card order of `docs/mac-design.md` step 7: mode, chat theme,
    /// the message bubble style as a value row, then the avatar's size
    /// and background as value rows.
    @ViewBuilder
    private var macSections: some View {
        Section {
            modeSegmented
        } header: {
            Text(localized("Mode", table: "Appearance"))
        }
        Section {
            chatThemeSwatches
            customBubbleColorPicker
        } header: {
            Text(localized("Chat theme", table: "Appearance"))
        }
        Section {
            LabeledContent {
                messageBubblesSegmented(expands: false)
            } label: {
                Text(localized("Message bubbles", table: "Appearance"))
            }
        }
        Section {
            LabeledContent {
                Menu {
                    avatarSizeItems
                } label: {
                    Text(verbatim: store.settings.avatarSize.title)
                }
                .menuStyle(.button)
                .maxPointerCursor()
                .fixedSize()
            } label: {
                Text(localized("Size", table: "Appearance"))
            }
            VStack(alignment: .leading, spacing: 4) {
                Text(localized("Background color", table: "Appearance"))
                avatarBackgroundSwatches
            }
        } header: {
            Text(localized("Avatar appearance", table: "Appearance"))
        }
    }

    /// The mode as a 3-way icon segmented control: sun, moon, monitor.
    /// Each segment keeps the `appearance-mode-<raw>` identifier the
    /// check rows carried, so tests pick a mode the same way.
    private var modeSegmented: some View {
        HStack(spacing: 2) {
            ForEach([AppearanceChoice.light, .dark, .system], id: \.self) { choice in
                Button {
                    store.settings.mode = choice
                } label: {
                    HStack(spacing: 6) {
                        choice.modeIcon.view(size: 16)
                            .accessibilityHidden(true)
                        MaxTheme.verbatim(choice.title, style: .body)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 6)
                    .background {
                        if store.settings.mode == choice {
                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                .fill(MaxTheme.ColorToken.surface.color)
                                .shadow(color: .black.opacity(0.12), radius: 4, y: 1)
                        }
                    }
                    .contentShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                }
                .buttonStyle(.plain)
                .maxPointerCursor()
                .accessibilityLabel(choice.title)
                .accessibilityAddTraits(store.settings.mode == choice ? .isSelected : [])
                .accessibilityIdentifier("appearance-mode-\(choice.rawValue)")
            }
        }
        .padding(2)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 10, style: .continuous)
        )
    }
    #endif

    // MARK: - Phone

    #if os(iOS)
    private var phoneLayout: some View {
        ScrollView {
            VStack(spacing: MaxTheme.Spacing.sectionGap) {
                AppearancePreview()
                phoneSection(localized("Chat theme", table: "Appearance")) {
                    VStack(spacing: 0) {
                        chatThemeSwatches
                        AppearanceDivider()
                        customBubbleColorPicker
                            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                            .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
                    }
                }
                phoneSection(localized("Message bubbles", table: "Appearance")) {
                    messageBubblesSegmented(expands: true)
                        .padding(MaxTheme.Spacing.screenMargin)
                }
                phoneSection(localized("Avatar appearance", table: "Appearance")) {
                    VStack(spacing: 0) {
                        avatarSizeRow
                        AppearanceDivider()
                        MaxTheme.text(localized("Background color", table: "Appearance"), style: .body)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                            .padding(.top, MaxTheme.Spacing.listRowVertical)
                        avatarBackgroundSwatches
                    }
                }
                phoneSection(localized("Mode", table: "Appearance")) {
                    VStack(spacing: 0) {
                        modeRows
                    }
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
        }
        .scrollIndicators(.hidden)
        .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
    }

    /// "Size" with the current size and the up-down glyph of a pop-up.
    private var avatarSizeRow: some View {
        HStack(spacing: 12) {
            MaxTheme.text(localized("Size", table: "Appearance"), style: .body)
            Spacer(minLength: 8)
            Menu {
                avatarSizeItems
            } label: {
                HStack(spacing: 4) {
                    MaxTheme.verbatim(
                        store.settings.avatarSize.title, style: .body, color: .textSecondary
                    )
                    MaxIcon.chevronsUpDown.view(size: 16)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .accessibilityHidden(true)
                }
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(localized("Size", table: "Appearance")))
            .accessibilityValue(store.settings.avatarSize.title)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
    }

    /// A section header over one `surface` card, as in `docs/design/settings.md`.
    private func phoneSection<Content: View>(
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
    #endif
}

#if os(macOS)
/// The segmented control's glyph for a mode: sun, moon, monitor.
private extension AppearanceChoice {
    var modeIcon: MaxIcon {
        switch self {
        case .light: return .sun
        case .dark: return .moon
        case .system: return .monitor
        }
    }
}
#endif
