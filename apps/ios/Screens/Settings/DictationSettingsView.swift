import MaxKit
import SwiftUI

/// Settings → Dictation: every language this iPhone can dictate in, each named in its own
/// words, with a check on the one dictation uses.
///
/// The rows are the Speech framework's supported locales on this device, so the list is
/// exactly the languages whose on-device models this iPhone runs; the choice is stored on
/// this device only. The Mac's picker stores its own.
struct DictationSettingsView: View {

    /// The accent the check wears: the chat theme's, read optionally so a preview
    /// without a store still draws.
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?
    /// The dictation language, read and written on this device. Until the owner picks one,
    /// it is the app's own language rather than a fixed Turkish.
    @AppStorage(dictationLocaleDefaultsKey) private var dictationLocale =
        defaultDictationLocaleIdentifier(appLanguage: appInterfaceLocale(bundle: .main))
    /// Nil until the device has answered with its languages.
    @State private var languages: [DictationLanguage]?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if let languages {
                    SettingsCard {
                        ForEach(languages) { language in
                            row(language)
                            if language.id != languages.last?.id {
                                SettingsDivider()
                            }
                        }
                    }
                    SettingsFooter(localized("Max turns your speech into text on this device.", table: "Shared"))
                } else {
                    ProgressView()
                        .frame(maxWidth: .infinity)
                        .accessibilityLabel("Loading languages")
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        .settingsHeader(
            title: String(localized: "Dictation"),
            buttonIcon: .back,
            buttonLabel: String(localized: "Back"),
            buttonEdge: .leading
        )
        .task {
            languages = dictationLanguages(
                supported: await DictationModel.supportedLanguageIdentifiers()
            )
        }
    }

    /// One language row: its own name, and a check on the language dictation uses.
    private func row(_ language: DictationLanguage) -> some View {
        let isSelected = language.identifier == dictationLocale
        return Button {
            dictationLocale = language.identifier
        } label: {
            HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
                MaxTheme.verbatim(language.name, style: .body)
                Spacer(minLength: 8)
                if isSelected {
                    MaxIcon.check.view(size: 20)
                        .foregroundStyle(Color(pair: appearance.tokens.accent))
                        .accessibilityHidden(true)
                }
            }
            .settingsRowFrame()
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(language.name)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("dictation-language-\(language.identifier)")
    }
}
