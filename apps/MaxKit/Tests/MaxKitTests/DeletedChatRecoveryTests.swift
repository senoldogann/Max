import Foundation
import XCTest
@testable import MaxKit

/// Nothing the owner typed is lost when another device deletes the chat:
/// its unsent messages come back in the message field of a new chat.
/// Found in the review of PR 325 (task 363, finding 2): leaving a gone
/// chat dropped its pending messages, and a failed send came back only
/// into an empty composer. A delete from this device's drawer still drops
/// them, and never says "another device" (finding 5).
@MainActor
final class DeletedChatRecoveryTests: DeletedChatTestCase {

    /// Two queued messages of A, oldest first, land in the composer of a
    /// new chat; the journal and A's cache are empty, and no chat list loads.
    func testQueuedMessagesOfAGoneChatComeBackInANewChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let journal = try addUnsentMessages(["first", "second"], to: session, in: "A")
        await loseConnection(session)

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        await reload.value

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertEqual(session.draft, "first\n\nsecond")
        XCTAssertFalse(session.draftIsDictated)
        XCTAssertEqual(session.notice, .chatDeletedElsewhereWithUnsentText)
        XCTAssertTrue(session.posts.isEmpty)
        XCTAssertTrue(try journal.load().isEmpty)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chats were listed")
        assertLive(session)
        await session.cacheWrite?.value
        XCTAssertNil(try store.load())
    }

    /// Text already in the composer stays first, then a blank line, then
    /// the recovered message.
    func testRecoveredTextFollowsTheDraftAlreadyThere() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        _ = try addUnsentMessages(["unsent"], to: session, in: "A")
        await loseConnection(session)
        session.setDraft("typing")

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        await reload.value

        XCTAssertNil(session.openConversationID)
        XCTAssertEqual(session.draft, "typing\n\nunsent")
        XCTAssertEqual(session.notice, .chatDeletedElsewhereWithUnsentText)
    }

    /// A send into A answers 404 while a second message waits behind it:
    /// both come back in a new chat, oldest first, and no "check this
    /// message" bubble or unsent message of A is left.
    func testAFailedSendAndTheMessageQueuedBehindItComeBack() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        session.engineHasQueue = true
        session.setDraft("first")
        await session.send(spoken: false, language: "en")
        session.setDraft("second")
        await session.send(spoken: false, language: "en")
        let first = try XCTUnwrap(session.posts.first)
        XCTAssertEqual(session.posts.count, 2)

        session.setForegroundActive(true)
        try await held("PUT /v1/conversations/A/messages/\(first.id.uuidString)")
            .answer(status: 404, body: notFound)
        await until("A left and the send ended") {
            session.openConversationID == nil && session.postTask == nil
        }

        XCTAssertEqual(session.draft, "first\n\nsecond")
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertFalse(session.transcript.messages.contains { $0.needsSendReview })
        XCTAssertNil(session.transcript.failure)
        XCTAssertTrue(session.posts.isEmpty)
        XCTAssertNil(session.retryPost)
        XCTAssertEqual(session.notice, .chatDeletedElsewhereWithUnsentText)
        assertLive(session)
        await session.cacheWrite?.value
        XCTAssertNil(try store.load())
    }

    /// A delete from this device's drawer still drops the chat's unsent
    /// messages and opens the newest remaining chat, with no notice.
    func testADrawerDeleteStillDropsUnsentMessages() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let journal = try addUnsentMessages(["unsent"], to: session, in: "A")

        let deleting = Task { await session.conversationWasDeleted(id: "A") }
        try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("B"))]")
        try await answerMode("B")
        try await answerMessages("B")
        await deleting.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.draft, "")
        XCTAssertTrue(session.posts.isEmpty)
        XCTAssertTrue(try journal.load().isEmpty)
        XCTAssertNil(session.notice)
    }

    /// The drawer is deleting A when A's reload answers 404 before the
    /// drawer reports the delete: the chat leaves as a drawer delete, and
    /// no notice blames another device.
    func testANotFoundForAChatThisDeviceIsDeletingShowsNoNotice() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let journal = try addUnsentMessages(["unsent"], to: session, in: "A")
        await loseConnection(session)
        session.deletionStarted(id: "A")

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("B"))]")
        try await answerMode("B")
        try await answerMessages("B")
        await reload.value
        await session.conversationWasDeleted(id: "A")

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertNil(session.notice)
        XCTAssertEqual(session.draft, "")
        XCTAssertTrue(try journal.load().isEmpty)
        assertLive(session)
    }

    /// A drawer delete that maxd refused leaves the mark behind no more: a
    /// later deletion on another device shows the notice again.
    func testAFailedDrawerDeleteStillLetsAnotherDeviceDeleteShowTheNotice() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.deletionStarted(id: "A")
        session.deletionFailed(id: "A")
        await loseConnection(session)

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
        await reload.value

        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
    }
}
