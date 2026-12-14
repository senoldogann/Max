import Foundation
import XCTest
@testable import MaxKit

/// The read-only history line: why the chat is read-only, what is behind
/// the Mac's silence when the phone can name it, and when the history on
/// screen was saved. Each sentence starts with a capital in English and
/// Turkish, so the saved time is never the first word of a sentence.
final class ChatOfflineNoticeTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)
    private let calendar = Calendar(identifier: .gregorian)
    private let english = Locale(identifier: "en")
    private let turkish = Locale(identifier: "tr")

    func testEnglishSentencesStartWithACapital() {
        let notice = chatOfflineNotice(
            cause: nil, savedAt: now, now: now, calendar: calendar, locale: english
        )

        XCTAssertEqual(notice, "Can’t reach Max on your Mac. Showing the chat saved just now.")
        assertEverySentenceStartsUppercase(notice)
    }

    /// Turkish words its second sentence with the time first, so the line
    /// used to read "… ulaşılamıyor. şimdi kaydedilen sohbet gösteriliyor."
    /// The sentence now opens with a capital, in Turkish's own casing.
    func testTurkishSentencesStartWithACapital() {
        let notice = chatOfflineNotice(
            cause: nil, savedAt: now, now: now, calendar: calendar, locale: turkish
        )

        XCTAssertEqual(
            notice,
            "Mac’teki Max’e ulaşılamıyor. Şimdi kaydedilen sohbet gösteriliyor."
        )
        assertEverySentenceStartsUppercase(notice)
    }

    /// A sentence that opens with a number keeps the case of the word after
    /// it: "5 Dk önce kaydedilen…" would read wrong.
    func testASentenceThatStartsWithANumberKeepsItsNextWord() {
        let notice = chatOfflineNotice(
            cause: nil, savedAt: now.addingTimeInterval(-5 * 60), now: now, calendar: calendar,
            locale: turkish
        )

        XCTAssertEqual(
            notice,
            "Mac’teki Max’e ulaşılamıyor. 5 dk önce kaydedilen sohbet gösteriliyor."
        )
    }

    /// Turkish has letter pairs that a locale-free uppercase gets wrong:
    /// "ş" is the only one here, and the line keeps it.
    func testTheTurkishCapitalKeepsTheLetter() {
        let notice = chatOfflineNotice(
            cause: nil, savedAt: now, now: now, calendar: calendar, locale: turkish
        )

        XCTAssertTrue(notice.contains(". Şimdi "), notice)
        XCTAssertFalse(notice.contains(". simdi "), notice)
    }

    /// A phone that lost a Mac it had just reached says why, and still says
    /// when the history on screen was saved.
    func testTheLineNamesTheCauseWhenThePhoneHasOne() {
        let notice = chatOfflineNotice(
            cause: .macAsleep(lastSeenAt: now.addingTimeInterval(-5 * 60)),
            savedAt: now, now: now, calendar: calendar, locale: english
        )

        XCTAssertEqual(
            notice,
            "Can’t reach Max on your Mac. It was last seen 5 min ago and has gone quiet, so your Mac is probably asleep. Wake it, then try again. Showing the chat saved just now."
        )
        assertEverySentenceStartsUppercase(notice)
    }

    func testTheTurkishLineNamesTheCauseToo() {
        let notice = chatOfflineNotice(
            cause: .tailscaleOff, savedAt: now, now: now, calendar: calendar, locale: turkish
        )

        XCTAssertEqual(
            notice,
            "Mac’teki Max’e ulaşılamıyor. Bu iPhone’da Tailscale kapalı. Tailscale’i aç, sonra tekrar dene. Şimdi kaydedilen sohbet gösteriliyor."
        )
        assertEverySentenceStartsUppercase(notice)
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
