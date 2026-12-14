import Foundation
import XCTest
@testable import MaxKit

/// Writing while maxd is unreachable (task 449): the composer takes text in
/// a chat that exists, the messages wait in the journal in the order they
/// were written, and each goes out once, under its own id, when the
/// connection is back.
@MainActor
final class OfflineComposeTests: DeletedChatTestCase {
    private let accepted = #"{"run_id":"r1","run_state":"running"}"#

    func testOnlyALostConnectionToAnExistingChatTakesText() {
        XCTAssertTrue(mayComposeOffline(connectionState: .lost, conversationID: "A"))
        XCTAssertFalse(mayComposeOffline(connectionState: .lost, conversationID: nil))
        XCTAssertFalse(mayComposeOffline(connectionState: .staleToken, conversationID: "A"))
        XCTAssertFalse(mayComposeOffline(connectionState: .updateNeeded(.app), conversationID: "A"))
        XCTAssertFalse(mayComposeOffline(connectionState: .updateNeeded(.mac), conversationID: "A"))
    }

    func testAnUnsentMessageSaysItWaitsForTheConnectionNotForTheReply() {
        XCTAssertEqual(queuedCaption(runState: .queued, runID: nil, isOffline: true), .waitingToSend)
        XCTAssertEqual(queuedCaption(runState: .queued, runID: nil, isOffline: false), .waitingInLine)
        XCTAssertEqual(queuedCaption(runState: .queued, runID: "r1", isOffline: true), .waitingInLine)
        XCTAssertNil(queuedCaption(runState: .running, runID: nil, isOffline: true))
        XCTAssertNil(queuedCaption(runState: nil, runID: nil, isOffline: true))
    }

    func testAJournalDateNeverFallsBehindTheNewestEntry() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        XCTAssertEqual(orderedJournalDate(now: now, after: nil), now)
        XCTAssertEqual(orderedJournalDate(now: now, after: now.addingTimeInterval(-5)), now)
        XCTAssertGreaterThan(orderedJournalDate(now: now, after: now), now)
        XCTAssertGreaterThan(
            orderedJournalDate(now: now, after: now.addingTimeInterval(10)), now.addingTimeInterval(10)
        )
    }

    /// Two messages written offline reach no engine, wait in the journal in
    /// order and show "Waiting to send"; the cache keeps only stored history.
    func testMessagesWrittenOfflineWaitInTheJournalInOrder() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        session.engineHasQueue = true
        await loseConnection(session)
        XCTAssertTrue(session.isReadOnly)
        XCTAssertTrue(session.canCompose)

        for text in ["first", "second", "third"] {
            session.setDraft(text)
            await session.send(spoken: false, language: "en")
        }

        XCTAssertEqual(session.draft, "")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "first", "second", "third"])
        XCTAssertEqual(session.posts.map(\.text), ["first", "second", "third"])
        XCTAssertTrue(session.posts.allSatisfy { $0.phase == .waiting })
        XCTAssertNil(session.postTask)
        let journal = try XCTUnwrap(session.pendingStore).load()
        XCTAssertEqual(journal.map(\.text), ["first", "second", "third"])
        XCTAssertEqual(journal.map(\.id), session.posts.map(\.id))
        let waiting = session.transcript.messages.dropFirst()
        XCTAssertTrue(waiting.allSatisfy {
            queuedCaption(runState: $0.runState, runID: $0.runID, isOffline: session.isReadOnly) == .waitingToSend
        })
        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    /// The connection returns: the messages post oldest first, one at a
    /// time, each under its journal id, and the journal empties.
    func testTheMessagesGoOutInOrderWhenTheConnectionIsBack() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.engineHasQueue = true
        await loseConnection(session)
        for text in ["first", "second"] {
            session.setDraft(text)
            await session.send(spoken: false, language: "en")
        }
        let ids = session.posts.map(\.id)
        session.setForegroundActive(true)

        let reconnecting = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await answerMessages("A")
        let firstPut = try await held("PUT /v1/conversations/A/messages/\(ids[0].uuidString)")
        XCTAssertEqual(session.posts.map(\.phase), [.postedWithID, .waiting])
        firstPut.answer(accepted)
        let secondPut = try await held("PUT /v1/conversations/A/messages/\(ids[1].uuidString)")
        secondPut.answer(#"{"run_id":"r2","run_state":"queued"}"#)
        await settle(reconnecting, "the reconnect ended")
        await until("both posts acknowledged") { session.posts.isEmpty && session.postTask == nil }

        XCTAssertEqual(try XCTUnwrap(session.pendingStore).load(), [])
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "first", "second"])
        assertLive(session)
    }

    /// The connection drops while a post is in flight: the entry stays
    /// queued, nothing is offered for review, and the same id goes out again
    /// on the next connection, so the engine sees one message.
    func testADropDuringAPostRepeatsTheSameIDAndNeverMakesTwoMessages() async throws {
        let (session, _) = try makeSession()
        let (post, put) = try await sendHeld("hello", from: session)

        put.fail(.networkConnectionLost)
        await until("the chat went offline") { session.connectionState == .lost && session.postTask == nil }

        XCTAssertEqual(session.posts.map(\.id), [post.id])
        XCTAssertEqual(session.posts.first?.phase, .postedWithID)
        XCTAssertEqual(session.draft, "")
        XCTAssertNil(session.retryPost)
        XCTAssertFalse(session.transcript.messages.contains { $0.needsSendReview })
        XCTAssertEqual(try XCTUnwrap(session.pendingStore).load().map(\.id), [post.id])

        let reconnecting = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await answerMessages("A")
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)").answer(accepted)
        await settle(reconnecting, "the reconnect ended")
        await until("the post was acknowledged") { session.posts.isEmpty && session.postTask == nil }
        XCTAssertEqual(try XCTUnwrap(session.pendingStore).load(), [])
    }

    /// A new chat has no conversation to write into: the composer stays off.
    func testANewChatStaysOffWhileOffline() async throws {
        let (session, _) = try makeSession()
        await loseConnection(session)

        XCTAssertNil(session.openConversationID)
        XCTAssertFalse(session.canCompose)
        session.setDraft("hello")
        await session.send(spoken: false, language: "en")
        XCTAssertEqual(session.draft, "hello")
        XCTAssertTrue(session.posts.isEmpty)
    }
}
