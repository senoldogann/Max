import Foundation
import XCTest
@testable import MaxKit

final class MemoryDocumentTests: XCTestCase {
    func testDecodesMemoryDocument() throws {
        let wire = """
        {"file":"memory","content":"# Notes\\n","sha256":"abc","bytes":8,
         "budget_bytes":16384,"updated_at":"2026-12-10T04:30:55Z"}
        """
        let memory = try JSONDecoder().decode(MemoryDocument.self, from: Data(wire.utf8))
        XCTAssertEqual(memory.file, .memory)
        XCTAssertEqual(memory.content, "# Notes\n")
        XCTAssertEqual(memory.sha256, "abc")
        XCTAssertEqual(memory.bytes, 8)
        XCTAssertEqual(memory.budgetBytes, 16_384)
        XCTAssertEqual(memory.updatedAt, "2026-12-10T04:30:55Z")
    }

    func testSoulHasNoBudget() throws {
        let wire = """
        {"file":"soul","content":"Plain words.","sha256":"abc","bytes":12,
         "budget_bytes":null,"updated_at":"2026-12-10T04:30:55Z"}
        """
        let soul = try JSONDecoder().decode(MemoryDocument.self, from: Data(wire.utf8))
        XCTAssertEqual(soul.file, .soul)
        XCTAssertNil(soul.budgetBytes)
    }

    func testSizeLabelAndBudget() {
        let locale = Locale(identifier: "en_US_POSIX")
        XCTAssertEqual(
            memorySizeLine(bytes: 12_698, budgetBytes: 16_384, locale: locale), "12.4 KB of 16 KB"
        )
        XCTAssertEqual(memorySizeLine(bytes: 0, budgetBytes: 16_384, locale: locale), "0 bytes of 16 KB")
        XCTAssertEqual(memorySizeLine(bytes: 2048, budgetBytes: nil, locale: locale), "2 KB")
    }

    func testFirstLineSkipsBlanksAndHeadingMarks() {
        XCTAssertEqual(memoryFirstLine(content: "# Soul\n\nWords."), "Soul")
        XCTAssertEqual(memoryFirstLine(content: "\n  Plain words.  \nMore"), "Plain words.")
        XCTAssertEqual(memoryFirstLine(content: "## Notes\n"), "Notes")
        XCTAssertEqual(memoryFirstLine(content: "#hashtag\n"), "#hashtag")
        XCTAssertEqual(memoryFirstLine(content: ""), String(localized: "This file is empty.", bundle: .module))
        XCTAssertEqual(memoryFirstLine(content: "\n \n"), String(localized: "This file is empty.", bundle: .module))
    }

    /// The empty-file line's English copy, resolved from the catalog in
    /// en_US: the lines above compare against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    /// (The size line and the updated text pin their own English copy
    /// by passing en_US to production.)
    func testEmptyFileLineIsEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("This file is empty."), "This file is empty.")
    }

    func testUpdatedText() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Europe/Helsinki")!
        let now = ISO8601DateFormatter().date(from: "2026-12-10T08:40:00Z")!
        XCTAssertEqual(
            memoryUpdatedText(
                updatedAt: "2026-12-10T08:39:30Z", now: now, calendar: calendar,
                locale: Locale(identifier: "en_US")
            ),
            "Updated just now"
        )
        XCTAssertEqual(
            memoryUpdatedText(
                updatedAt: "2026-12-10T08:34:59.500Z", now: now, calendar: calendar,
                locale: Locale(identifier: "en_US")
            ),
            "Updated 5 min ago"
        )
        XCTAssertNil(
            memoryUpdatedText(updatedAt: "not a date", now: now, calendar: calendar, locale: Locale(identifier: "en_US"))
        )
    }

    func testCardDateText() {
        var helsinki = Calendar(identifier: .gregorian)
        helsinki.timeZone = TimeZone(identifier: "Europe/Helsinki")!
        XCTAssertEqual(
            memoryCardDateText(updatedAt: "2026-12-10T04:30:55Z", calendar: helsinki),
            "10.12.26"
        )
        // 23:30 UTC is already the next day in Helsinki.
        XCTAssertEqual(
            memoryCardDateText(updatedAt: "2026-12-09T23:30:00.500Z", calendar: helsinki),
            "10.12.26"
        )
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = TimeZone(identifier: "UTC")!
        XCTAssertEqual(
            memoryCardDateText(updatedAt: "2026-01-05T00:00:00Z", calendar: utc),
            "05.01.26"
        )
        XCTAssertNil(memoryCardDateText(updatedAt: "not a date", calendar: utc))
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
