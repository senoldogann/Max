import Foundation
import Speech

/// Downloads the on-device dictation model for one locale, on the same path `Dictation` uses.
///
/// The onboarding window installs the model before the owner ever records, so this is
/// public and separate from a recording session.
@MainActor
public enum DictationModel {
    /// True when the locale's model is already installed for dictation.
    /// `installedLocales` names locales as `tr_TR` while ours are `tr-TR`, so both sides
    /// compare as BCP 47.
    public static func isInstalled(locale: Locale) async -> Bool {
        let identifier = locale.identifier(.bcp47)
        let installed = await DictationTranscriber.installedLocales
        return installed.contains { $0.identifier(.bcp47) == identifier }
    }

    /// Every locale this device can dictate in, in the form the picker's rows and the
    /// stored setting use: the dictation transcriber's own list, so the picker offers
    /// exactly the languages whose models this device runs.
    public static func supportedLanguageIdentifiers() async -> [String] {
        let locales = await DictationTranscriber.supportedLocales
        return locales.map { $0.identifier(.bcp47) }
    }

    /// Downloads and installs the locale's model. Does nothing when it is already installed.
    /// A failure is `DictationError.modelDownloadFailed` and keeps the underlying cause.
    public static func install(locale: Locale) async throws {
        if await isInstalled(locale: locale) { return }
        let transcriber = DictationTranscriber(locale: locale, preset: .progressiveLongDictation)
        do {
            if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
                try await request.downloadAndInstall()
            }
        } catch {
            throw DictationError.modelDownloadFailed(error.localizedDescription)
        }
    }
}
