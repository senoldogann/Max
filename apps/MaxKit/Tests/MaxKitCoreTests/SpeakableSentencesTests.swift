import Foundation
import XCTest
@testable import MaxKitCore

/// The sentence splitter behind spoken replies, in Turkish and English.
final class SpeakableSentencesTests: XCTestCase {

    func testCompleteSentencesAreReadyAndTheTailIsHeld() {
        let result = speakableSentences(
            buffer: "I found three flights. The first one leaves at nine. It costs",
            isFinal: false
        )
        XCTAssertEqual(
            result.sentences,
            ["I found three flights.", "The first one leaves at nine."]
        )
        XCTAssertEqual(result.rest, "It costs")
    }

    func testFinalFlushesTheTailWithoutPunctuation() {
        let result = speakableSentences(buffer: "Uçuşu buldum. Fiyatı uygun", isFinal: true)
        XCTAssertEqual(result.sentences, ["Uçuşu buldum.", "Fiyatı uygun"])
        XCTAssertEqual(result.rest, "")
    }

    func testStreamingDeltasJoinThroughTheRest() {
        var buffer = ""
        var spoken: [String] = []
        for delta in ["Merhaba. Uçu", "ş saat dokuzda. Fiyatı ", "3.5 bin lira."] {
            buffer += delta
            let result = speakableSentences(buffer: buffer, isFinal: false)
            spoken += result.sentences
            buffer = result.rest
        }
        let final = speakableSentences(buffer: buffer, isFinal: true)
        spoken += final.sentences
        XCTAssertEqual(
            spoken,
            ["Merhaba.", "Uçuş saat dokuzda.", "Fiyatı 3.5 bin lira."]
        )
    }

    func testDecimalsAbbreviationsAndURLsDoNotSplit() {
        let result = speakableSentences(
            buffer: "Dr. Smith paid 3.5 dollars, e.g. by card, vs. cash. "
                + "See https://example.com/a.b for details. Örn. bu sayfa vb. kaynaklar açık.",
            isFinal: true
        )
        XCTAssertEqual(
            result.sentences,
            [
                "Dr. Smith paid 3.5 dollars, e.g. by card, vs. cash.",
                "See https://example.com/a.b for details.",
                "Örn. bu sayfa vb. kaynaklar açık.",
            ]
        )
    }

    func testQuestionExclamationAndEllipsisEndSentences() {
        let result = speakableSentences(
            buffer: "Hazır mısın? Evet! Bekle… Şimdi başlıyoruz.",
            isFinal: true
        )
        XCTAssertEqual(
            result.sentences,
            ["Hazır mısın?", "Evet!", "Bekle…", "Şimdi başlıyoruz."]
        )
    }

    func testMarkdownIsStrippedForSpeech() {
        let result = speakableSentences(
            buffer: """
                ## Sonuçlar

                - **Birinci** uçuş `TK123` ile.
                - İkinci uçuş [burada](https://example.com) listelendi.
                """,
            isFinal: true
        )
        XCTAssertEqual(
            result.sentences,
            ["Sonuçlar", "Birinci uçuş TK123 ile.", "İkinci uçuş burada listelendi."]
        )
    }

    func testCodeBlockIsReplacedInEnglish() {
        let result = speakableSentences(
            buffer: "Here is the fix.\n\n```swift\nlet x = 1\n```\n\nIt compiles now.",
            isFinal: true
        )
        XCTAssertEqual(
            result.sentences,
            ["Here is the fix.", "I put the code in the chat.", "It compiles now."]
        )
    }

    func testCodeBlockIsReplacedInTurkish() {
        let result = speakableSentences(
            buffer: "Düzeltme hazır.\n\n```swift\nlet x = 1\n```\n\nŞimdi derleniyor.",
            isFinal: true
        )
        XCTAssertEqual(
            result.sentences,
            ["Düzeltme hazır.", "Kodu sohbete yazdım.", "Şimdi derleniyor."]
        )
    }

    func testUnclosedCodeBlockIsHeldWhileStreaming() {
        let streaming = speakableSentences(
            buffer: "Here it is.\n\n```swift\nlet x =",
            isFinal: false
        )
        XCTAssertEqual(streaming.sentences, ["Here it is."])
        XCTAssertTrue(streaming.rest.contains("```"))

        let finished = speakableSentences(
            buffer: streaming.rest + " 1\n```\nDone.",
            isFinal: true
        )
        XCTAssertEqual(finished.sentences, ["I put the code in the chat.", "Done."])
    }

    func testEmptyAndPunctuationOnlyBuffersSayNothing() {
        XCTAssertEqual(speakableSentences(buffer: "", isFinal: true).sentences, [])
        XCTAssertEqual(speakableSentences(buffer: "  \n\n ", isFinal: true).sentences, [])
        XCTAssertEqual(speakableSentences(buffer: "...", isFinal: true).sentences, [])
    }
}
