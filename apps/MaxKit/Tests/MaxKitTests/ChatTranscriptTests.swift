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

    func testDoneAndErrorEndTheRunWithAReaction() {
        let running = startingRun(with: "Hi", at: now, in: .idle(messages: []))

        let done = applying(.done, at: now, to: running)
        XCTAssertFalse(done.isRunning)
        XCTAssertEqual(done.pendingReactions, [.completed])

        let failed = applying(.error(code: .quota, message: "limit used up"), at: now, to: running)
        XCTAssertEqual(failed.failure, "limit used up")
        XCTAssertEqual(resolveAvatarState(avatarSnapshot(of: failed, isConnected: true)), .blocked)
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

        var unknown = stored
        unknown.role = "system"
        XCTAssertThrowsError(try chatMessage(from: unknown))
    }

    func testAReplyThatNeverArrivedLeavesACaption() {
        let owner = MessageOut(
            id: "4e1e9d99f1fe4f4bb4885f195cbccf36",
            conversationID: "c",
            role: "user",
            text: "Merhaba",
            createdAt: "2026-12-10T02:34:33.572808+00:00",
            failure: MessageFailureOut(
                code: .interrupted,
                message: "maxd stopped before this run finished"
            )
        )
        var replied = owner
        replied.failure = nil
        var refused = owner
        refused.failure = MessageFailureOut(code: .quota, message: "limit used up")

        XCTAssertEqual(loadingFailure(of: [owner]), "Max stopped before this reply finished.")
        XCTAssertEqual(loadingFailure(of: [replied]), nil)
        XCTAssertEqual(loadingFailure(of: []), nil)
        XCTAssertEqual(loadingFailure(of: [owner, refused]), "limit used up")
    }
}
