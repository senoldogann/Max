import Foundation
import XCTest
@testable import MaxKit

final class ChatTranscriptTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)

    func testStreamedTextBuildsOneReplyAndToolCallsSplitIt() {
        var transcript = startingRun(with: "Find a flight", at: now, in: .idle(messages: []))
        let events: [RunEvent] = [
            .textDelta("Looking "),
            .textDelta("now."),
            .toolCall(id: "c1", name: "browser_navigate", argumentsJSON: nil),
        ]
        for event in events {
            transcript = applying(event, at: now, to: transcript)
        }

        XCTAssertEqual(transcript.messages.map(\.text), ["Find a flight", "Looking now."])
        XCTAssertEqual(transcript.activeToolName, "browser_navigate")
        XCTAssertEqual(resolveAvatarState(avatarSnapshot(of: transcript, isConnected: true)), .browserUse)

        transcript = applying(.textDelta("Found one."), at: now, to: transcript)
        XCTAssertEqual(transcript.messages.map(\.text), ["Find a flight", "Looking now.", "Found one."])
        XCTAssertNil(transcript.activeToolName)
    }

    func testMemoryToolCallPlaysTheMemoryReaction() {
        var transcript = startingRun(with: "Remember I like tea", at: now, in: .idle(messages: []))
        transcript = applying(
            .toolCall(id: "c1", name: "mcp__max__memory_append", argumentsJSON: nil), at: now, to: transcript
        )
        XCTAssertEqual(transcript.pendingReactions, [.memorySaving])
        XCTAssertEqual(resolveAvatarState(avatarSnapshot(of: transcript, isConnected: true)), .memorySaving)

        let browsing = applying(
            .toolCall(id: "c2", name: "browser_navigate", argumentsJSON: nil),
            at: now, to: startingRun(with: "Hi", at: now, in: .idle(messages: []))
        )
        XCTAssertEqual(browsing.pendingReactions, [])
    }

    func testDoneAndErrorEndTheRunWithAReaction() {
        let running = startingRun(with: "Hi", at: now, in: .idle(messages: []))

        let done = applying(.done, at: now, to: running)
        XCTAssertFalse(done.isRunning)
        XCTAssertEqual(done.pendingReactions, [.completed])

        let failed = applying(
            .error(code: .quota, message: "limit used up", detail: nil),
            at: now, to: running, locale: Locale(identifier: "en_US")
        )
        XCTAssertEqual(failed.failure, "Your model provider’s usage limit was reached.")
        XCTAssertEqual(resolveAvatarState(avatarSnapshot(of: failed, isConnected: true)), .blocked)
    }

    func testAWaitingMessageKeepsItsBubbleAndDoesNotInterruptTheReply() throws {
        let first = UUID()
        let second = UUID()
        var chat = queuingOwnerMessage(id: first, text: "First", at: now, in: .idle(messages: []))
        chat = followingReply(for: first, in: chat)
        let start = try JSONDecoder().decode(RunEvent.self, from: Data(#"{"type":"started"}"#.utf8))
        chat = applying(start, at: now, to: chat)
        chat = queuingOwnerMessage(id: second, text: "Second", at: now, in: chat)
        XCTAssertTrue(chat.isRunning)
        XCTAssertEqual(chat.messages.last?.runState, .queued)
        chat = applying(.textDelta("First reply"), at: now, to: chat)
        chat = applying(.done, at: now, to: chat)
        XCTAssertEqual(chat.messages.map(\.text), ["First", "First reply", "Second"])
        XCTAssertEqual(chat.messages.last?.id, second)
        chat = followingReply(for: second, in: chat)
        XCTAssertFalse(chat.isRunning)
        chat = applying(start, at: now, to: chat)
        XCTAssertTrue(chat.isRunning)
        XCTAssertEqual(chat.messages.last?.runState, .running)
    }

    func testStoredMessagesMapFromTheEngine() throws {
        let stored = MessageOut(
            id: "4e1e9d99f1fe4f4bb4885f195cbccf36",
            conversationID: "c",
            role: "user",
            text: "Merhaba",
            createdAt: "2026-12-10T02:34:33.572808+00:00",
            failure: nil
        )
        let message = try chatMessage(from: stored)
        XCTAssertEqual(message.role, .owner)
        XCTAssertEqual(message.id.uuidString, "4E1E9D99-F1FE-4F4B-B488-5F195CBCCF36")
        XCTAssertEqual(try isoDate("2026-12-10T02:34:33+00:00").timeIntervalSince1970, 1_796_870_073)

        // An unknown role came from the engine, not the owner, so it
        // shows on the assistant side with its text, keeping the raw role.
        var unknown = stored
        unknown.role = "system"
        let system = try chatMessage(from: unknown)
        XCTAssertEqual(system.role, .assistant)
        XCTAssertFalse(system.role.isOwner)
        XCTAssertEqual(system.rawRole, "system")
        XCTAssertEqual(system.text, "Merhaba")
        XCTAssertNil(try chatMessage(from: stored).rawRole)
    }

    func testAListWithAnUnknownRoleStillShowsEveryMessage() throws {
        let stored = try JSONDecoder().decode(
            [MessageOut].self,
            from: Data("""
                [{"id":"4e1e9d99f1fe4f4bb4885f195cbccf36","conversation_id":"c1",
                  "role":"user","text":"Hi","created_at":"2026-12-10T00:00:00Z"},
                 {"id":"4e1e9d99f1fe4f4bb4885f195cbccf37","conversation_id":"c1",
                  "role":"system","text":"The run was paused","created_at":"2026-12-10T00:01:00Z"},
                 {"id":"4e1e9d99f1fe4f4bb4885f195cbccf38","conversation_id":"c1",
                  "role":"assistant","text":"Hello","created_at":"2026-12-10T00:02:00Z"}]
                """.utf8)
        )
        let messages = try stored.map(chatMessage(from:))
        XCTAssertEqual(messages.map(\.text), ["Hi", "The run was paused", "Hello"])
        XCTAssertEqual(messages.map(\.role), [.owner, .assistant, .assistant])
        XCTAssertEqual(messages[1].rawRole, "system")
        XCTAssertNil(messages[0].rawRole)
        XCTAssertNil(messages[2].rawRole)
    }

    func testAReplyThatNeverArrivedLeavesACaptionOnItsMessage() throws {
        let owner = MessageOut(
            id: "4e1e9d99f1fe4f4bb4885f195cbccf36",
            conversationID: "c",
            role: "user",
            text: "Merhaba",
            createdAt: "2026-12-10T02:34:33.572808+00:00",
            failure: MessageFailureOut(
                code: .interrupted,
                message: "maxd stopped before this run finished", errorDetail: nil
            )
        )
        var replied = owner
        replied.failure = nil
        var refused = owner
        refused.failure = MessageFailureOut(code: .quota, message: "limit used up", errorDetail: nil)

        XCTAssertEqual(
            try chatMessage(from: owner, locale: Locale(identifier: "en_US")).failure,
            "Max stopped before this reply finished."
        )
        XCTAssertNil(try chatMessage(from: replied).failure)
        XCTAssertEqual(
            try chatMessage(from: refused, locale: Locale(identifier: "en_US")).failure,
            "Your model provider’s usage limit was reached."
        )
    }

    /// The interrupted caption's English copy, resolved from the catalog in
    /// en_US: the caption above compares against the catalog in the
    /// machine's locale, so this test pins the key's English value.
    func testInterruptedCaptionIsEnglishInEnglishLocale() {
        XCTAssertEqual(
            englishString("Max stopped before this reply finished.", table: "API"),
            "Max stopped before this reply finished."
        )
    }
}

/// The catalog's English value for a key, so a test can pin the key's
/// English copy without depending on the machine's locale.
private func englishString(_ key: String.LocalizationValue, table: String) -> String {
    String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
}
