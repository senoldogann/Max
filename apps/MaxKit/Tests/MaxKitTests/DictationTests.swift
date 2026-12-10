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
