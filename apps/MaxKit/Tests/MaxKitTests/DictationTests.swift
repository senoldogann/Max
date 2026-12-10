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

    func testDictationLocaleThrowsOnAnythingElse() {
        XCTAssertThrowsError(try dictationLocale(from: "de-DE")) { error in
            XCTAssertEqual(error as? DictationLocaleError, .unsupported("de-DE"))
        }
        XCTAssertThrowsError(try dictationLocale(from: ""))
        XCTAssertThrowsError(try dictationLocale(from: "tr"))
        XCTAssertThrowsError(try dictationLocale(from: "en_US"))
    }

    // MARK: - DictationError

    func testDictationErrorKeepsTheUnderlyingCause() {
        XCTAssertTrue(DictationError.startFailed("boom").localizedDescription.contains("boom"))
        XCTAssertTrue(DictationError.modelDownloadFailed("boom").localizedDescription.contains("boom"))
        XCTAssertTrue(DictationError.stopFailed("boom").localizedDescription.contains("boom"))
        XCTAssertEqual(
            DictationError.noAudioFormat.localizedDescription,
            String(localized: "Max could not find an audio format for this dictation model.", bundle: .module)
        )
    }

    /// The no-audio-format error's English copy, resolved from the catalog
    /// in en_US: the description above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    func testNoAudioFormatErrorIsEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("Max could not find an audio format for this dictation model."),
            "Max could not find an audio format for this dictation model."
        )
    }

    // MARK: - Stored setting

    func testStoredDictationLocaleFallsBackToTurkish() throws {
        let defaults = try XCTUnwrap(UserDefaults(suiteName: "DictationTests"))
        defaults.removeObject(forKey: dictationLocaleDefaultsKey)
        XCTAssertEqual(storedDictationLocaleIdentifier(defaults: defaults), "tr-TR")
        defaults.set("en-US", forKey: dictationLocaleDefaultsKey)
        XCTAssertEqual(storedDictationLocaleIdentifier(defaults: defaults), "en-US")
        defaults.removeObject(forKey: dictationLocaleDefaultsKey)
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
