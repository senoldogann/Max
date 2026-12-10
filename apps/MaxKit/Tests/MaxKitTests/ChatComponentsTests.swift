import Foundation
import XCTest
@testable import MaxKit

/// The pure rules behind the chat components: the composer's send rule, the inline
/// Markdown parser and the date separator's titles.
final class ChatComponentsTests: XCTestCase {

    // MARK: - Composer

    func testComposerSendsOnlyText() {
        XCTAssertFalse(ComposerSendRule.canSend(""))
        XCTAssertFalse(ComposerSendRule.canSend("   "))
        XCTAssertFalse(ComposerSendRule.canSend("\n\t "))
        XCTAssertTrue(ComposerSendRule.canSend("hi"))
        XCTAssertTrue(ComposerSendRule.canSend("  hi  "))
        XCTAssertTrue(ComposerSendRule.canSend("çok iyi"))
    }

    // MARK: - Inline Markdown

    func testPlainTextIsUnchanged() {
        let text = "The invoices are ready."
        let parsed = MarkdownInline.attributed(text)

        XCTAssertEqual(String(parsed.characters), text)
        XCTAssertTrue(parsed.runs.allSatisfy { $0.inlinePresentationIntent == nil })
        XCTAssertTrue(MarkdownInline.links(in: text).isEmpty)
    }

    func testBoldAndItalicParse() {
        let parsed = MarkdownInline.attributed("**bold** and *italic*")
        let intents = parsed.runs.compactMap(\.inlinePresentationIntent)

        XCTAssertEqual(String(parsed.characters), "bold and italic")
        XCTAssertTrue(intents.contains { $0.contains(.stronglyEmphasized) })
        XCTAssertTrue(intents.contains { $0.contains(.emphasized) })
    }

    func testCodeSpanParses() {
        let parsed = MarkdownInline.attributed("see `messages`")
        let intents = parsed.runs.compactMap(\.inlinePresentationIntent)

        XCTAssertEqual(String(parsed.characters), "see messages")
        XCTAssertTrue(intents.contains { $0.contains(.code) })
    }

    func testLinkKeepsItsDestination() {
        let text = "read [the doc](https://example.com/a)"
        let parsed = MarkdownInline.attributed(text)

        XCTAssertEqual(String(parsed.characters), "read the doc")
        XCTAssertEqual(MarkdownInline.links(in: text).map(\.absoluteString), ["https://example.com/a"])
    }

    /// Block syntax must stay literal inside a bubble.
    func testHeadingsStayLiteral() {
        let parsed = MarkdownInline.attributed("# Not a heading")
        XCTAssertEqual(String(parsed.characters), "# Not a heading")
    }

    // MARK: - Date separator

    func testDateSeparatorTitles() throws {
        let calendar = Calendar(identifier: .gregorian)
        let now = Date(timeIntervalSince1970: 1_797_000_000)
        let yesterday = try XCTUnwrap(calendar.date(byAdding: .day, value: -1, to: now))
        let lastWeek = try XCTUnwrap(calendar.date(byAdding: .day, value: -7, to: now))
        let english = Locale(identifier: "en_US")

        XCTAssertEqual(
            ChatDateSeparator.title(for: now, calendar: calendar, locale: english, now: now),
            "Today"
        )
        XCTAssertEqual(
            ChatDateSeparator.title(for: yesterday, calendar: calendar, locale: english, now: now),
            "Yesterday"
        )
        XCTAssertFalse(
            ChatDateSeparator.title(for: lastWeek, calendar: calendar, locale: english, now: now).isEmpty
        )
    }
}
