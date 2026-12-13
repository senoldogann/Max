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

    /// The dots stay up while a reply is collected and while tools run;
    /// only the popped-in bubble, an approval, or the run's end stops them.
    func testTypingStaysUntilTheBubblePopsInOrAnApprovalAsks() {
        let now = Date(timeIntervalSince1970: 100)
        let started = startingRun(with: "Hello", at: now, in: .idle(messages: []))
        XCTAssertTrue(showsChatTypingIndicator(started))
        XCTAssertTrue(showsChatTypingIndicator(applying(.textDelta("Hi"), at: now, to: started)))
        let tool = applying(
            .toolCall(id: "one", name: "browser_look", argumentsJSON: nil), at: now, to: started
        )
        XCTAssertTrue(showsChatTypingIndicator(tool))
        XCTAssertFalse(showsChatTypingIndicator(applying(.done, at: now, to: started)))
        let waiting = requestingApproval(ApprovalRequestedEvent(id: "one", category: .send, categories: [.send], summary: "Send"), in: started)
        XCTAssertFalse(showsChatTypingIndicator(waiting))
    }

    // MARK: - Markdown blocks

    func testBulletAndNumberedListsParse() {
        let blocks = markdownBlocks("Özet:\n- ilk **madde**\n* ikinci\n• üçüncü\n1. bir\n2) iki\n\nSon.")
        XCTAssertEqual(blocks, [
            .paragraph("Özet:"),
            .bullet(text: "ilk **madde**", indent: 0),
            .bullet(text: "ikinci", indent: 0),
            .bullet(text: "üçüncü", indent: 0),
            .numbered(number: 1, text: "bir", indent: 0),
            .numbered(number: 2, text: "iki", indent: 0),
            .paragraph("Son."),
        ])
    }

    func testIndentedItemsNestAndContinue() {
        let blocks = markdownBlocks("- üst\n  - alt\n    devamı\n- sonraki")
        XCTAssertEqual(blocks, [
            .bullet(text: "üst", indent: 0),
            .bullet(text: "alt devamı", indent: 1),
            .bullet(text: "sonraki", indent: 0),
        ])
    }

    func testHeadingsParseAndLoneDashesStayText() {
        XCTAssertEqual(
            markdownBlocks("# Başlık\nmetin\n## Plan"),
            [.heading(level: 1, text: "Başlık"), .paragraph("metin"), .heading(level: 2, text: "Plan")]
        )
        XCTAssertEqual(markdownBlocks("#etiket"), [.paragraph("#etiket")])
        XCTAssertEqual(
            markdownBlocks("a - b\n1.5 saat\n-\n2026. yıl"),
            [.paragraph("a - b\n1.5 saat\n-\n2026. yıl")]
        )
    }

    func testFencedCodeKeepsItsLinesAndRulesSplitBlocks() {
        XCTAssertEqual(
            markdownBlocks("Komut:\n```swift\nlet x = 1\n  - not a bullet\n```\n---\nSon.\n* * *"),
            [
                .paragraph("Komut:"),
                .code(language: "swift", text: "let x = 1\n  - not a bullet"),
                .rule,
                .paragraph("Son."),
                .rule,
            ]
        )
        XCTAssertEqual(markdownBlocks("```\nyarım"), [.code(language: nil, text: "yarım")])
    }

    func testBlockSpacingKeepsListsTightAndParagraphsApart() {
        let bullet = MarkdownBlock.bullet(text: "a", indent: 0)
        let numbered = MarkdownBlock.numbered(number: 1, text: "b", indent: 0)
        let paragraph = MarkdownBlock.paragraph("c")
        XCTAssertEqual(markdownBlockSpacing(above: nil, block: paragraph), 0)
        XCTAssertEqual(markdownBlockSpacing(above: bullet, block: numbered), 4)
        XCTAssertEqual(markdownBlockSpacing(above: paragraph, block: bullet), 10)
        XCTAssertEqual(markdownBlockSpacing(above: bullet, block: paragraph), 10)
        XCTAssertEqual(markdownBlockSpacing(above: .heading(level: 2, text: "h"), block: paragraph), 6)
    }

    func testEmptyStateOnlyForATranscriptWithNothingInIt() {
        XCTAssertTrue(showsChatEmptyState(.idle(messages: [])))
        var failed = ChatTranscript.idle(messages: [])
        failed.failure = "Max couldn’t reach your Mac."
        XCTAssertFalse(showsChatEmptyState(failed))
        let message = ChatMessage(id: UUID(), role: .owner, text: "Hi", date: .now, failure: nil)
        XCTAssertFalse(showsChatEmptyState(.idle(messages: [message])))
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

    func testTimeSeparatorLabelsShowTheDayOnlyBeforeToday() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "UTC"))
        let english = Locale(identifier: "en_GB")
        let turkish = Locale(identifier: "tr_TR")
        // 2026-12-11 13:26 UTC.
        let now = Date(timeIntervalSince1970: 1_796_995_560)
        let today = ChatTimeSeparator(date: now, includesDay: true)
        let yesterday = ChatTimeSeparator(date: now.addingTimeInterval(-86_400), includesDay: true)
        let earlier = ChatTimeSeparator(date: now.addingTimeInterval(-2 * 86_400), includesDay: true)
        let lastYear = ChatTimeSeparator(date: now.addingTimeInterval(-365 * 86_400), includesDay: true)

        XCTAssertEqual(today.label(calendar: calendar, locale: english, now: now), "13:26")
        XCTAssertEqual(yesterday.label(calendar: calendar, locale: english, now: now), "Yesterday 13:26")
        XCTAssertEqual(yesterday.label(calendar: calendar, locale: turkish, now: now), "Dün 13:26")
        XCTAssertEqual(earlier.label(calendar: calendar, locale: english, now: now), "9 Dec 13:26")
        XCTAssertEqual(earlier.label(calendar: calendar, locale: turkish, now: now), "9 Ara 13:26")
        XCTAssertTrue(lastYear.label(calendar: calendar, locale: english, now: now).contains("2025"))
    }
}

