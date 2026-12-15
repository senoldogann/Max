import Foundation
import XCTest
@testable import MaxKit

/// The pure dictation rules: joining spoken text into the draft and mapping the stored
/// language setting to a supported locale.
final class DictationTests: XCTestCase {

    // MARK: - composerDraft

    func testComposerDraftJoinsSpokenTextToTypedText() {
        XCTAssertEqual(composerDraft(afterDictation: "world", existingDraft: "hello"), "hello world")
        XCTAssertEqual(composerDraft(afterDictation: "dünya", existingDraft: "merhaba"), "merhaba dünya")
    }

    func testComposerDraftTrimsWhitespaceAndJoinsWithOneSpace() {
        XCTAssertEqual(
            composerDraft(afterDictation: "  world  ", existingDraft: "  hello  "),
            "hello world"
        )
    }

    func testComposerDraftKeepsEitherSideAlone() {
        XCTAssertEqual(composerDraft(afterDictation: "merhaba", existingDraft: ""), "merhaba")
        XCTAssertEqual(composerDraft(afterDictation: "", existingDraft: "hello"), "hello")
        XCTAssertEqual(composerDraft(afterDictation: "   ", existingDraft: "   "), "")
    }

    func testComposerDraftJoinsPartialTranscriptTheSameWay() {
        XCTAssertEqual(composerDraft(afterDictation: "wor", existingDraft: "hello"), "hello wor")
        XCTAssertEqual(composerDraft(afterDictation: "wor", existingDraft: ""), "wor")
    }

    // MARK: - dictationLocale

    func testDictationLocaleFromStoredSetting() throws {
        XCTAssertEqual(try dictationLocale(from: "tr-TR").identifier, "tr-TR")
        XCTAssertEqual(try dictationLocale(from: "en-US").identifier, "en-US")
    }

    /// Every full locale a device offers is a dictation language, so the iPhone is not
    /// held to the Mac picker's two.
    func testDictationLocaleAcceptsEveryFullLocale() throws {
        XCTAssertEqual(try dictationLocale(from: "de-DE").identifier, "de-DE")
        XCTAssertEqual(try dictationLocale(from: "ja-JP").identifier, "ja-JP")
    }

    func testDictationLocaleThrowsOnAnythingElse() {
        // "": no language; "tr": no region, so no dictation model; "en_US": not BCP 47.
        for stored in ["", "tr", "en_US"] {
            XCTAssertThrowsError(try dictationLocale(from: stored)) { error in
                XCTAssertEqual(error as? DictationLocaleError, .unsupported(stored))
            }
        }
    }

    // MARK: - dictationLanguages

    /// The picker's rows: one per supported locale, sorted by identifier, each named in
    /// its own language with its region.
    func testDictationLanguagesNamesEachSupportedLocale() {
        let languages = dictationLanguages(supported: ["tr-TR", "en-US", "de-DE"])

        XCTAssertEqual(languages.map(\.identifier), ["de-DE", "en-US", "tr-TR"])
        XCTAssertEqual(
            languages.map(\.name),
            ["Deutsch (Deutschland)", "English (United States)", "Türkçe (Türkiye)"]
        )
    }

    /// A device can report one locale in both forms and twice over; the picker shows it
    /// once, in the BCP 47 form the stored setting holds.
    func testDictationLanguagesDedupesOneLocale() {
        let languages = dictationLanguages(supported: ["en-US", "en_US", "en-US"])

        XCTAssertEqual(languages.map(\.identifier), ["en-US"])
    }

    /// A device whose dictation models are not downloaded yet lists no language, and the
    /// picker invents none.
    func testDictationLanguagesOfNoSupportedLocaleIsEmpty() {
        XCTAssertEqual(dictationLanguages(supported: []), [])
    }

    // MARK: - Default language

    /// The language before the owner picks one follows the app's interface language:
    /// Turkish for a Turkish app, English for an English one.
    func testDefaultDictationLocaleFollowsTheAppLanguage() {
        XCTAssertEqual(
            defaultDictationLocaleIdentifier(appLanguage: Locale(identifier: "tr")), "tr-TR"
        )
        XCTAssertEqual(
            defaultDictationLocaleIdentifier(appLanguage: Locale(identifier: "tr-TR")), "tr-TR"
        )
        XCTAssertEqual(
            defaultDictationLocaleIdentifier(appLanguage: Locale(identifier: "en")), "en-US"
        )
        XCTAssertEqual(
            defaultDictationLocaleIdentifier(appLanguage: Locale(identifier: "en-GB")), "en-US"
        )
    }

    // MARK: - DictationError

    func testDictationErrorKeepsTheUnderlyingCause() {
        XCTAssertTrue(DictationError.startFailed("boom").localizedDescription.contains("boom"))
        XCTAssertTrue(DictationError.modelDownloadFailed("boom").localizedDescription.contains("boom"))
        XCTAssertTrue(DictationError.stopFailed("boom").localizedDescription.contains("boom"))
        XCTAssertEqual(
            DictationError.noAudioFormat.localizedDescription,
            String(localized: "Max could not find an audio format for this dictation model.", table: "Dictation", bundle: .module)
        )
    }

    /// The no-audio-format error's English copy, resolved from the catalog
    /// in en_US: the description above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    func testNoAudioFormatErrorIsEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("Max could not find an audio format for this dictation model.", table: "Dictation"),
            "Max could not find an audio format for this dictation model."
        )
    }

    // MARK: - Stored setting

    /// Found in the merge queue of PR #647: the suite name was fixed, so two
    /// MaxKit test runs on one Mac shared one persistent domain and one run's
    /// reset could land between the other's write and read. The suite is now
    /// unique per test and removed when the test ends.
    func testStoredDictationLocaleKeepsTheStoredLanguage() throws {
        let suite = "DictationTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite) }
        XCTAssertEqual(
            storedDictationLocaleIdentifier(defaults: defaults, fallback: "en-US"), "en-US"
        )
        defaults.set("de-DE", forKey: dictationLocaleDefaultsKey)
        XCTAssertEqual(
            storedDictationLocaleIdentifier(defaults: defaults, fallback: "en-US"), "de-DE"
        )
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
