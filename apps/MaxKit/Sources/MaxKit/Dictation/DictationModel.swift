import Foundation
import Speech

/// Downloads the on-device dictation model for one locale, on the same path `Dictation` uses.
///
/// The onboarding window installs the model before the owner ever records, so this is
/// public and separate from a recording session.
@MainActor
public enum DictationModel {
    /// True when the locale's model is already installed for dictation.
    public static func isInstalled(locale: Locale) async -> Bool {
        let identifier = locale.identifier
        let installed = await DictationTranscriber.installedLocales
        return installed.contains { $0.identifier == identifier }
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
