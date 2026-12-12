import Foundation
import XCTest
@testable import MaxKit

/// The read-only history line: why the chat is read-only and when it was
/// saved. Each sentence starts with a capital in English and Turkish, so
/// the saved time is never the first word of a sentence.
final class ChatOfflineNoticeTests: XCTestCase {

    func testEnglishSentencesStartWithACapital() {
        let notice = chatOfflineNotice(savedText: "just now", locale: Locale(identifier: "en"))

        XCTAssertEqual(notice, "Can’t reach Max on your Mac. Showing the chat saved just now.")
        assertEverySentenceStartsUppercase(notice)
    }

    /// Turkish words its second sentence with the time first, so the line
    /// used to read "… ulaşılamıyor. şimdi kaydedilen sohbet gösteriliyor."
    /// The sentence now opens with a capital, in Turkish's own casing.
    func testTurkishSentencesStartWithACapital() {
        let notice = chatOfflineNotice(savedText: "şimdi", locale: Locale(identifier: "tr"))

        XCTAssertEqual(
            notice,
            "Mac’teki Max’e ulaşılamıyor. Şimdi kaydedilen sohbet gösteriliyor."
        )
        assertEverySentenceStartsUppercase(notice)
    }

    /// A sentence that opens with a number keeps the case of the word after
    /// it: "5 Dk önce kaydedilen…" would read wrong.
    func testASentenceThatStartsWithANumberKeepsItsNextWord() {
        let notice = chatOfflineNotice(savedText: "5 dk önce", locale: Locale(identifier: "tr"))

        XCTAssertEqual(
            notice,
            "Mac’teki Max’e ulaşılamıyor. 5 dk önce kaydedilen sohbet gösteriliyor."
        )
    }

    /// Turkish has letter pairs that a locale-free uppercase gets wrong:
    /// "ş" is the only one here, and the line keeps it.
    func testTheTurkishCapitalKeepsTheLetter() {
        let notice = chatOfflineNotice(savedText: "şimdi", locale: Locale(identifier: "tr"))

        XCTAssertTrue(notice.contains(". Şimdi "), notice)
        XCTAssertFalse(notice.contains(". simdi "), notice)
    }

    private func assertEverySentenceStartsUppercase(
        _ text: String,
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        let sentences = text.components(separatedBy: ". ").filter { !$0.isEmpty }
        XCTAssertGreaterThan(sentences.count, 1, "“\(text)” is one sentence", file: file, line: line)
        for sentence in sentences {
            guard let first = sentence.first else { continue }
            XCTAssertTrue(
                first.isUppercase,
                "“\(sentence)” starts with a lower-case letter",
                file: file,
                line: line
            )
        }
    }
}
