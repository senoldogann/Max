import SwiftUI

/// The two layouts of the privacy screen. The phone uses the settings
/// sheet's grouped cards; the Mac uses a grouped form, like every other
/// pane of its Settings window.
extension PrivacyScreen {

    var keepsHeader: String {
        privacySentence("What Max keeps", locale: locale)
    }

    var yourDataHeader: String {
        privacySentence("Your data", locale: locale)
    }

    var chromeHistoryHeader: String {
        privacySentence("Chrome history", locale: locale)
    }

    var eraseHeader: String {
        privacySentence("Erase Max", locale: locale)
    }

    @ViewBuilder
    func loadedLayout(_ summary: PrivacySummary) -> some View {
        #if os(macOS)
        macLayout(summary)
        #else
        phoneLayout(summary)
        #endif
    }

    /// A failed first load: the shared failure state with its retry.
    func failureLayout(_ failure: String) -> some View {
        ScrollView {
            MaxStateView(
                icon: .alert, title: privacyResource("Couldn’t load privacy"),
                failure: failure,
                action: MaxStateAction(
                    title: localized("Try again", table: "Shared"), isRunning: isLoading,
                    perform: { Task { await load() } }
                )
            )
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        }
    }

    func noticeLine() -> some View {
        MaxTheme.verbatim(notice ?? "", style: .caption, color: .textPrimary)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .accessibilityIdentifier("privacy-notice")
    }

    /// The location opt-in switch (task 460), the same on both apps:
    /// the engine stores it, the iPhone attaches, the Mac only controls.
    @ViewBuilder
    var turnLocationToggle: some View {
        if let enabled = turnLocationEnabled {
            Toggle(
                isOn: Binding(
                    get: { enabled },
                    set: { value in Task { await setTurnLocation(value) } }
                )
            ) {
                Text(verbatim: privacySentence("Attach my location to messages", locale: locale))
            }
            .toggleStyle(.maxSwitch)
            .accessibilityIdentifier("privacy-turn-location")
        }
    }

    /// The Chrome history tick, its warning, the snapshot line and the
    /// import button: one section, the same on iPhone and Mac. On the
    /// phone the tick and button are disabled; only the Mac may change
    /// them, and the note under them says so.
    @ViewBuilder
    func chromeHistoryContent(_ status: ChromeHistoryStatus) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Toggle(isOn: chromeHistoryBinding) {
                Text(verbatim: privacySentence("Keep Chrome history", locale: locale))
            }
            .toggleStyle(.maxSwitch)
            .disabled(isPhoneSurface || isChangingChromeHistory)
            .accessibilityIdentifier("privacy-chrome-history-toggle")
            MaxTheme.verbatim(
                privacySentence(
                    "Max will keep a copy of the pages you visited in Chrome (titles and addresses, last 90 days) on this Mac, so it can find a page again when you ask. When it searches, the matching titles and addresses are sent to the AI provider like other chat content. You can delete the copy at any time in Settings.", locale: locale
                ),
                style: .caption
            )
            .fixedSize(horizontal: false, vertical: true)
            if let snapshot = chromeHistorySnapshot {
                MaxTheme.verbatim(snapshot, style: .caption)
                    .accessibilityIdentifier("privacy-chrome-history-snapshot")
            }
            Button {
                Task { await importChromeHistory() }
            } label: {
                HStack(spacing: 8) {
                    Text(verbatim: chromeHistoryImportLabel(status))
                    if isImportingChromeHistory {
                        ProgressView().controlSize(.small)
                    }
                }
            }
            .maxPointerCursor()
            .disabled(isPhoneSurface || !status.consent || isImportingChromeHistory)
            .accessibilityIdentifier("privacy-chrome-history-import")
            if status.importedCount > 0 {
                Button(role: .destructive) {
                    isConfirmingChromeHistoryDelete = true
                } label: {
                    HStack(spacing: 8) {
                        Text(
                            verbatim: privacySentence(
                                "Delete imported history", locale: locale
                            )
                        )
                        if isDeletingChromeHistory {
                            ProgressView().controlSize(.small)
                        }
                    }
                }
                .disabled(isDeletingChromeHistory)
                .accessibilityIdentifier("privacy-chrome-history-delete")
            }
            if isPhoneSurface {
                MaxTheme.verbatim(
                    privacySentence("Changing this needs your Mac.", locale: locale),
                    style: .caption
                )
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func chromeHistoryImportLabel(_ status: ChromeHistoryStatus) -> String {
        if status.importedAt == nil {
            return privacySentence("Import now", locale: locale)
        }
        return privacySentence("Re-import", locale: locale)
    }

    /// The tick; flipping it asks the engine, which answers with the
    /// stored state the toggle then shows.
    private var chromeHistoryBinding: Binding<Bool> {
        Binding(
            get: { chromeHistory?.consent ?? false },
            set: { enabled in
                if enabled != (chromeHistory?.consent ?? false) {
                    Task { await setChromeHistoryConsent(enabled) }
                }
            }
        )
    }

    // MARK: - Mac

    #if os(macOS)
    private func macLayout(_ summary: PrivacySummary) -> some View {
        Form {
            Section {
                ForEach(countRows) { row in
                    LabeledContent {
                        Text(verbatim: row.value)
                    } label: {
                        Text(verbatim: row.label)
                    }
                }
            } header: {
                Text(verbatim: keepsHeader)
            } footer: {
                MaxTheme.verbatim(keepsFooter, style: .caption)
            }
            Section {
                Button {
                    Task { await downloadArchive() }
                } label: {
                    HStack(spacing: 8) {
                        Text(verbatim: privacySentence("Download", locale: locale))
                        if isExporting {
                            ProgressView().controlSize(.small)
                        }
                    }
                }
                .maxPointerCursor()
                .disabled(isExporting)
                .accessibilityIdentifier("privacy-download")
            } header: {
                Text(verbatim: yourDataHeader)
            } footer: {
                MaxTheme.verbatim(downloadSentence, style: .caption)
            }
            if turnLocationEnabled != nil {
                Section {
                    turnLocationToggle
                } header: {
                    Text(verbatim: locationHeader)
                } footer: {
                    Text(verbatim: locationSentence)
                }
            }
            if let chromeHistory {
                Section {
                    chromeHistoryContent(chromeHistory)
                } header: {
                    Text(verbatim: chromeHistoryHeader)
                }
            }
            if let chromeHistory {
                Section {
                    chromeHistoryContent(chromeHistory)
                } header: {
                    Text(verbatim: chromeHistoryHeader)
                }
            }
            Section {
                TextField(privacyConfirmationWord, text: $typedConfirmation)
                .accessibilityIdentifier("privacy-confirm-field")
                Button(role: .destructive) {
                    requestErase()
                } label: {
                    HStack(spacing: 8) {
                        Text(verbatim: privacySentence("Erase Max", locale: locale))
                        if isErasing {
                            ProgressView().controlSize(.small)
                            Text(verbatim: progressLabel)
                        }
                    }
                }
                .maxPointerCursor()
                .disabled(!confirmationMatches || isErasing)
                .accessibilityIdentifier("privacy-erase")
            } header: {
                Text(verbatim: eraseHeader)
            } footer: {
                MaxTheme.verbatim(eraseSentence + "\n\n" + confirmationSentence, style: .caption)
            }
            if notice != nil {
                Section {
                    noticeLine()
                }
            }
        }
        .formStyle(.grouped)
    }
    #endif

    // MARK: - Phone

    #if os(iOS)
    private func phoneLayout(_ summary: PrivacySummary) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                phoneHeader(keepsHeader)
                SettingsCard {
                    ForEach(countRows) { row in
                        countRowView(row)
                        if row.id != countRows.last?.id {
                            SettingsDivider()
                        }
                    }
                }
                phoneFooter(keepsFooter)
                phoneHeader(yourDataHeader)
                    .padding(.top, 16)
                SettingsCard {
                    downloadRowView
                }
                phoneFooter(downloadSentence)
                if turnLocationEnabled != nil {
                    phoneHeader(locationHeader)
                        .padding(.top, 16)
                    SettingsCard {
                        turnLocationToggle
                            .settingsRowFrame()
                    }
                    phoneFooter(locationSentence)
                }
                if let chromeHistory {
                    phoneHeader(chromeHistoryHeader)
                        .padding(.top, 16)
                    SettingsCard {
                        chromeHistoryContent(chromeHistory)
                            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                            .padding(.vertical, 10)
                    }
                }
                phoneHeader(eraseHeader)
                    .padding(.top, 16)
                SettingsCard {
                    confirmationRowView
                    SettingsDivider()
                    eraseRowView
                }
                phoneFooter(eraseSentence)
                if notice != nil {
                    noticeLine()
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.vertical, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
    }

    private func countRowView(_ row: CountRow) -> some View {
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            MaxTheme.verbatim(row.label, style: .body)
            Spacer(minLength: 8)
            MaxTheme.verbatim(row.value, style: .caption)
        }
        .settingsRowFrame()
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("privacy-count-\(row.id)")
    }

    private var downloadRowView: some View {
        Button {
            Task { await downloadArchive() }
        } label: {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                SettingsRowIcon(.fileText)
                MaxTheme.verbatim(privacySentence("Download", locale: locale), style: .body)
                Spacer(minLength: 8)
                if isExporting {
                    ProgressView()
                } else {
                    SettingsChevron()
                }
            }
            .settingsRowFrame()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(isExporting)
        .accessibilityIdentifier("privacy-download")
    }

    private var confirmationRowView: some View {
        VStack(alignment: .leading, spacing: 6) {
            MaxTheme.verbatim(confirmationSentence, style: .caption)
            TextField(privacyConfirmationWord, text: $typedConfirmation)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .textFieldStyle(.roundedBorder)
                .accessibilityIdentifier("privacy-confirm-field")
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 10)
    }

    private var eraseRowView: some View {
        Button(role: .destructive) {
            requestErase()
        } label: {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                MaxTheme.verbatim(
                    privacySentence("Erase Max", locale: locale), style: .body,
                    color: .destructiveText
                )
                Spacer(minLength: 8)
                if isErasing {
                    ProgressView()
                    MaxTheme.verbatim(progressLabel, style: .caption)
                }
            }
            .settingsRowFrame()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!confirmationMatches || isErasing)
        .accessibilityIdentifier("privacy-erase")
    }

    private func phoneHeader(_ title: String) -> some View {
        MaxTheme.verbatim(title, style: .sectionHeader)
    }

    private func phoneFooter(_ sentence: String) -> some View {
        MaxTheme.verbatim(sentence, style: .caption)
            .fixedSize(horizontal: false, vertical: true)
    }
    #endif
}
