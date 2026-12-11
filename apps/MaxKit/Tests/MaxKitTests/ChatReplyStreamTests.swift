import Foundation
import XCTest
@testable import MaxKit

/// The pure parts that keep a streaming reply from re-rendering the chat:
/// held-back text deltas, the shared ISO 8601 parser and the Markdown cache.
@MainActor
final class ChatReplyStreamTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)
    private let english = Locale(identifier: "en_US")

    func testASecondTextDeltaLeavesThePublishedTranscriptEqual() {
        let running = startingRun(with: "Hi", at: now, in: .idle(messages: []))
        let first = streaming(.textDelta("Hello"), at: now, into: running, pending: .empty, locale: english)
        XCTAssertNotNil(first.transcript.collectingReplyID)

        let second = streaming(
            .textDelta(" there"), at: now, into: first.transcript, pending: first.pending, locale: english
        )
        XCTAssertEqual(second.transcript, first.transcript)
        XCTAssertEqual(second.pending.text, " there")
    }

    func testCrossingTheWritingThresholdPublishesOnlyTheLength() {
        let running = startingRun(with: "Hi", at: now, in: .idle(messages: []))
        var step = streaming(.textDelta("a"), at: now, into: running, pending: .empty, locale: english)
        let chunk = String(repeating: "b", count: writingThreshold)
        step = streaming(.textDelta(chunk), at: now, into: step.transcript, pending: step.pending, locale: english)

        XCTAssertEqual(step.transcript.streamedTextLength, writingThreshold + 1)
        XCTAssertEqual(step.transcript.messages.last?.text, "a")
        XCTAssertEqual(resolveAvatarState(avatarSnapshot(of: step.transcript, isConnected: true)), .writing)
    }

    /// Holding deltas back changes when the transcript publishes, never
    /// what it ends up as.
    func testHeldTextEndsWhereTheFullFoldEnds() {
        let running = startingRun(with: "Find a flight", at: now, in: .idle(messages: []))
        let events: [RunEvent] = [
            .textDelta("Looking "), .textDelta("now."), .usage(inputTokens: 1, outputTokens: 2),
            .toolCall(id: "c1", name: "browser_navigate", argumentsJSON: nil),
            .textDelta("Found "), .textDelta("one."), .done,
        ]
        var folded = running
        var step = ChatStreamStep(transcript: running, pending: .empty)
        for event in events {
            folded = applying(event, at: now, to: folded, locale: english)
            step = streaming(event, at: now, into: step.transcript, pending: step.pending, locale: english)
        }

        // Reply ids are fresh UUIDs on each path, so compare all but them.
        let held = step.transcript
        XCTAssertEqual(held.messages.map(\.text), ["Find a flight", "Looking now.", "Found one."])
        XCTAssertEqual(held.messages.map(\.text), folded.messages.map(\.text))
        XCTAssertEqual(held.messages.map(\.role), folded.messages.map(\.role))
        XCTAssertEqual(held.completedReplyID, held.messages.last?.id)
        XCTAssertEqual(held.isRunning, folded.isRunning)
        XCTAssertEqual(held.streamedTextLength, folded.streamedTextLength)
        XCTAssertEqual(held.pendingReactions, folded.pendingReactions)
        XCTAssertEqual(step.pending, .empty)
    }

    func testIsoDateParsesTheEngineFormatsWithAndWithoutFraction() throws {
        XCTAssertEqual(
            try isoDate("2026-12-10T02:34:33.572808+00:00").timeIntervalSince1970,
            1_796_870_073.572808, accuracy: 0.000_001
        )
        XCTAssertEqual(try isoDate("2026-12-10T02:34:35+00:00").timeIntervalSince1970, 1_796_870_075)
        XCTAssertEqual(try isoDate("2026-12-10T02:34:35Z").timeIntervalSince1970, 1_796_870_075)
        XCTAssertThrowsError(try isoDate("10 Dec 2026"))
    }

    func testACachedMarkdownParseReturnsTheSameBlocks() {
        let text = "# Plan\n\n- **one** with `code`\n- see #12\n\n```\nlet x = 1\n```"
        let style = MarkdownStyle(
            lists: true, linkColor: MaxTheme.ColorToken.link.color,
            codeForeground: MaxTheme.ColorToken.textSecondary.color
        )

        let first = MarkdownRenderCache.rows(for: text, style: style)
        // A fresh read of the same tokens must find the cached entry.
        let again = MarkdownRenderCache.rows(
            for: text,
            style: MarkdownStyle(
                lists: true, linkColor: MaxTheme.ColorToken.link.color,
                codeForeground: MaxTheme.ColorToken.textSecondary.color
            )
        )

        // The cache key holds colors: each token must read as an equal color every time.
        XCTAssertEqual(MaxTheme.ColorToken.link.color, MaxTheme.ColorToken.link.color)
        XCTAssertEqual(first, styledMarkdownRows(text, style: style))
        XCTAssertEqual(again, first)
        XCTAssertEqual(first.count, markdownBlocks(text).count)
    }
}
