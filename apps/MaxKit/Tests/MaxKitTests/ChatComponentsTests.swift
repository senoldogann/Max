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

    func testBareReferencesAreStyledWithoutInventingLinks() {
        let parsed = MarkdownInline.attributed("Özet #2208, not ticket#42, `#1907`, or [#123](https://example.com).")
        let ranges = MarkdownInline.referenceRanges(in: parsed)

        XCTAssertEqual(ranges.map { String(parsed[$0].characters) }, ["#2208"])
        XCTAssertEqual(MarkdownInline.links(in: "[#123](https://example.com)").map(\.host), ["example.com"])
    }

    func testTypingStopsWithFirstTextOrAnApproval() {
        let now = Date(timeIntervalSince1970: 100)
        let started = startingRun(with: "Hello", at: now, in: .idle(messages: []))
        XCTAssertTrue(showsChatTypingIndicator(started))
        XCTAssertFalse(showsChatTypingIndicator(applying(.textDelta("Hi"), at: now, to: started)))
        XCTAssertFalse(showsChatTypingIndicator(applying(.done, at: now, to: started)))
        let waiting = requestingApproval(id: "one", category: .send, summary: "Send", in: started)
        XCTAssertFalse(showsChatTypingIndicator(waiting))
    }

    func testLatestBrowserCaptionDoesNotFollowOtherWorkOrFinishedRuns() {
        let now = Date(timeIntervalSince1970: 100)
        let start = startingRun(with: "Look", at: now, in: .idle(messages: []))
        let browser = applying(.toolCall(id: "one", name: "browser_look", argumentsJSON: nil), at: now, to: start)
        let desktop = applying(.toolCall(id: "two", name: "desktop_look", argumentsJSON: nil), at: now, to: browser)
        XCTAssertEqual(chatBrowserCaption(browser), String(localized: "Reading the page", bundle: .module))
        XCTAssertNil(chatBrowserCaption(desktop))
        XCTAssertNil(chatBrowserCaption(applying(.done, at: now, to: browser)))
    }

    /// The browser caption's English copy, resolved from the catalog in
    /// en_US: the caption above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    /// (The date separator's own English copy is pinned by
    /// `testDateSeparatorTitles`, which passes en_US to production.)
    func testBrowserCaptionIsEnglishInEnglishLocale() {
        XCTAssertEqual(englishString("Reading the page"), "Reading the page")
    }

    // MARK: - Date separator

    func testTimeSeparatorsMarkTheStartAndAConversationGap() {
        let start = Date(timeIntervalSince1970: 0)
        let dates = [start, start.addingTimeInterval(60), start.addingTimeInterval(1860)]
        let messages = dates.map {
            ChatMessage(id: UUID(), role: .owner, text: "Hello", date: $0, failure: nil)
        }
        let separators = chatTimeSeparators(messages, calendar: Calendar(identifier: .gregorian))

        XCTAssertEqual(Set(separators.keys), [messages[0].id, messages[2].id])
        XCTAssertTrue(separators[messages[0].id]?.includesDay == true)
        XCTAssertTrue(separators[messages[2].id]?.includesDay == false)
    }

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

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue) -> String {
    String(localized: LocalizedStringResource(key, locale: Locale(identifier: "en_US"), bundle: .module))
}
