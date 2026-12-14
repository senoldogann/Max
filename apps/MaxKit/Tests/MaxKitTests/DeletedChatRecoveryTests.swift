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
    /// new chat; A's cache is empty, no chat list loads, and the journal
    /// keeps both, marked recovered, so the text survives the app being
    /// killed (review round 2, item 2); none of them is ever posted.
    func testQueuedMessagesOfAGoneChatComeBackInANewChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let journal = try await addUnsentMessages(["first", "second"], to: session, in: "A")
        await loseConnection(session)

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        await reload.value

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertEqual(session.draft, "first\n\nsecond")
        XCTAssertFalse(session.draftIsDictated)
        XCTAssertEqual(session.notice, .chatDeletedElsewhereWithUnsentText)
        XCTAssertFalse(session.posts.contains { $0.phase.mayPost(queueSupported: true) })
        XCTAssertEqual(try journal.load().map(\.text), ["first", "second"])
        XCTAssertEqual(try journal.load().map(\.isRecovered), [true, true])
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
        _ = try await addUnsentMessages(["unsent"], to: session, in: "A")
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
        XCTAssertFalse(session.posts.contains { $0.phase.mayPost(queueSupported: true) })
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
        let journal = try await addUnsentMessages(["unsent"], to: session, in: "A")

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
        let journal = try await addUnsentMessages(["unsent"], to: session, in: "A")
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

    /// Only a message that failed to send, back in the composer for
    /// review, when the chat is found gone: it is unsent text too. A new
    /// chat opens with the text once and the recovery notice, and the
    /// journal keeps it (review round 2, item 3).
    func testAFailedMessageAloneIsRecoveredOnce() async throws {
        let (session, _) = try makeSession()
        try await failOneSend(session, text: "hi")
        XCTAssertEqual(session.draft, "hi")

        await loseConnection(session)
        try await reconnectFindingAGone(session)

        XCTAssertNil(session.openConversationID)
        XCTAssertEqual(session.draft, "hi")
        XCTAssertNil(session.retryPost)
        XCTAssertEqual(session.notice, .chatDeletedElsewhereWithUnsentText)
        XCTAssertEqual(try XCTUnwrap(session.pendingStore).load().map(\.isRecovered), [true])
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chats were listed")
    }

    /// The owner rewrote the failed message in the composer before the
    /// chat was found gone: the original text, no longer in the draft, is
    /// appended after the rewrite, never lost (review round 2, item 3).
    func testAFailedMessageEditedInTheComposerIsAppended() async throws {
        let (session, _) = try makeSession()
        try await failOneSend(session, text: "hi")
        session.setDraft("hello there")

        await loseConnection(session)
        try await reconnectFindingAGone(session)

        XCTAssertNil(session.openConversationID)
        XCTAssertEqual(session.draft, "hello there\n\nhi")
        XCTAssertEqual(session.notice, .chatDeletedElsewhereWithUnsentText)
    }

    /// A queued message of X, a chat the owner is not in, answers 404: the
    /// owner lands in a new chat with the text, and the notice says it was
    /// a chat they wrote in, not the one on screen (review round 2, item 6).
    func testUnsentTextOfAChatThatIsNotOpenSaysWhichChatWasDeleted() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await session.loadPendingPosts()
        let post = PendingChatSend(
            id: UUID(), conversationID: "X", text: "for X", date: .now,
            spokenLanguage: nil, dictated: false, phase: .waiting
        )
        try XCTUnwrap(session.pendingStore).save(post)
        session.posts.append(post)
        session.engineHasQueue = true

        session.setForegroundActive(true)
        try await held("PUT /v1/conversations/X/messages/\(post.id.uuidString)")
            .answer(status: 404, body: notFound)
        await until("X left and the send ended") {
            session.openConversationID == nil && session.postTask == nil
        }

        XCTAssertEqual(session.draft, "for X")
        XCTAssertEqual(session.notice, .writtenChatDeletedElsewhere)
    }

    /// The failed message "ok" is under review and the owner rewrote the
    /// composer to "book it", which contains "ok" only inside a word, before
    /// the chat was found gone (review round 4, item 3): "ok" is appended
    /// once, and its entry stays in the journal until the composer is
    /// emptied.
    func testAFailedMessageFoundOnlyInsideAWordOfTheDraftIsAppended() async throws {
        let (session, _) = try makeSession()
        try await failOneSend(session, text: "ok")
        session.setDraft("book it")
        let journal = try XCTUnwrap(session.pendingStore)

        await loseConnection(session)
        try await reconnectFindingAGone(session)

        XCTAssertEqual(session.draft, "book it\n\nok")
        XCTAssertEqual(try journal.load().map(\.isRecovered), [true])
        session.setDraft("")
        XCTAssertTrue(try journal.load().isEmpty)
    }

    /// The failed message "ok" is under review and the owner left it in
    /// the composer with a trailing space (review round 5, item 3): the
    /// composer still reads as holding it, so nothing is appended.
    func testAFailedMessageWithATrailingSpaceInTheDraftIsNotAppended() async throws {
        try await assertDraftHoldsFailedMessage("ok", draft: "ok ")
    }

    /// The same with a single Return after the message (review round 5,
    /// item 3).
    func testAFailedMessageWithATrailingNewlineInTheDraftIsNotAppended() async throws {
        try await assertDraftHoldsFailedMessage("ok", draft: "ok\n")
    }

    /// The same with the message as its own part after a blank line written
    /// with CRLF line ends (review round 5, item 3).
    func testAFailedMessageAfterACRLFBlankLineIsNotAppended() async throws {
        try await assertDraftHoldsFailedMessage("ok", draft: "note\r\n\r\nok")
    }

    // MARK: - Helpers

    /// Opens A and sends one message that maxd refuses with a 500: it waits
    /// for review in the composer.
    private func failOneSend(_ session: ChatSession, text: String) async throws {
        try await open(session, "A")
        session.engineHasQueue = true
        session.setDraft(text)
        await session.send(spoken: false, language: "en")
        let post = try XCTUnwrap(session.posts.first)
        session.setForegroundActive(true)
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            .answer(status: 500, body: #"{"detail":"boom"}"#)
        await until("the send failed") { session.postTask == nil && session.retryPost != nil }
        session.setForegroundActive(false)
    }

    /// Fails the send of `text`, sets the composer to `draft`, then finds A
    /// gone: the draft stays as the owner left it, and the entry stays in
    /// the journal, marked recovered, until the composer is emptied.
    private func assertDraftHoldsFailedMessage(_ text: String, draft: String) async throws {
        let (session, _) = try makeSession()
        try await failOneSend(session, text: text)
        session.setDraft(draft)
        let journal = try XCTUnwrap(session.pendingStore)

        await loseConnection(session)
        try await reconnectFindingAGone(session)

        XCTAssertEqual(session.draft, draft, "the failed message was appended a second time")
        XCTAssertEqual(try journal.load().map(\.isRecovered), [true])
        session.setDraft("")
        XCTAssertTrue(try journal.load().isEmpty)
    }
}
