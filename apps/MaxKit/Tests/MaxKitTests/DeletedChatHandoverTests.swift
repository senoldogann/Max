import Foundation
import XCTest
@testable import MaxKit

/// A chat deleted on another device, across the replacement the roots make
/// when the chat reaches maxd again, and across the app being killed.
/// Found in review round 2 of PR 325 (task 363): the replacement opened the
/// newest chat and put the recovered text in its composer (item 1), the
/// text lived only in memory (item 2), a discarded session still handled
/// its post in flight (item 5), and the own-delete mark was lost (item 7).
@MainActor
final class DeletedChatHandoverTests: DeletedChatTestCase {

    /// A with queued text is deleted while offline; on return the session
    /// is replaced through the handover. The replacement shows a new chat
    /// with the text and the notice, and never loads the chat list or B.
    func testTheReplacementOfARecoveredChatStaysOnANewChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        _ = try await addUnsentMessages(["queued"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)

        let successor = try await replace(session, store: store)

        XCTAssertNil(successor.openConversationID)
        XCTAssertTrue(successor.transcript.messages.isEmpty)
        XCTAssertEqual(successor.draft, "queued")
        XCTAssertEqual(successor.notice, .chatDeletedElsewhereWithUnsentText)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chat list was loaded")
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/B/messages"), "B was loaded")
    }

    /// (a) After a recovery the app is killed: a new session over the same
    /// stores puts the text, once, in the composer of a new chat, and
    /// nothing is posted to the deleted chat.
    func testRecoveredTextSurvivesTheAppBeingKilled() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        _ = try await addUnsentMessages(["one", "two"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)
        session.stopWatching()

        let restarted = try await startSuccessor(of: session, store: store)

        XCTAssertNil(restarted.openConversationID)
        XCTAssertEqual(restarted.draft, "one\n\ntwo")
        XCTAssertEqual(restarted.notice, .writtenChatDeletedElsewhere)
        restarted.setForegroundActive(true)
        XCTAssertNil(restarted.postTask, "a recovered message was posted")
    }

    /// (b) The owner sends the recovered text: its entries leave the
    /// journal, and a later session shows no recovered text.
    func testSendingRecoveredTextClearsItFromTheJournal() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let journal = try await addUnsentMessages(["kept"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)
        XCTAssertEqual(try journal.load().map(\.phase), [.recovered])

        session.engineHasQueue = true
        let sending = Task { await session.send(spoken: false, language: "en") }
        try await held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
        await settle(sending, "the send ended")

        XCTAssertEqual(try journal.load().map(\.conversationID), ["N"])
        XCTAssertEqual(try journal.load().map(\.text), ["kept"])
        session.stopWatching()
        let restarted = try await startSuccessor(of: session, store: store)
        XCTAssertEqual(restarted.draft, "")
        XCTAssertNil(restarted.notice)
    }

    /// (c) The owner empties the composer: the recovered entries leave the
    /// journal, and a later session shows no recovered text.
    func testEmptyingTheComposerClearsRecoveredText() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let journal = try await addUnsentMessages(["dropped"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)
        XCTAssertEqual(try journal.load().map(\.phase), [.recovered])

        session.setDraft("")

        XCTAssertTrue(try journal.load().isEmpty)
        session.stopWatching()
        let restarted = try await startSuccessor(of: session, store: store)
        XCTAssertEqual(restarted.draft, "")
        XCTAssertNil(restarted.notice)
    }

    /// (d) The reconnect after a recovery ends unavailable, so no session
    /// takes the draft over; the next session that exists has the text.
    func testRecoveredTextSurvivesAReconnectThatEndsUnavailable() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        _ = try await addUnsentMessages(["later"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)
        // What becomeUnavailable does: the session is dropped, nothing is handed over.
        session.stopWatching()

        let next = try await startSuccessor(of: session, store: store)

        XCTAssertEqual(next.draft, "later")
        XCTAssertNil(next.openConversationID)
    }

    /// A delete started from the drawer on the old session, whose 404
    /// arrives on the replacement: no notice blames another device.
    func testTheOwnDeleteMarkCarriesOverToTheReplacement() async throws {
        let (session, store) = try makeSession()
        session.deletionStarted(id: "A")
        let handover = session.handover()
        session.stopWatching()
        let successor = makeSuccessor(of: session, store: store)
        successor.prepare(replacing: handover)

        let opening = Task { await successor.open(conversationID: "A") }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations/A").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
        await settle(opening, "the open ended")

        XCTAssertNil(successor.notice)
    }

    /// A post in flight when the root discards the session answers 404: the
    /// dead session changes nothing, and the live one recovers the text once.
    func testAPostInFlightAtTheDiscardThatFindsTheChatGone() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        session.stopWatching()
        let live = makeSuccessor(of: session, store: store)
        await live.loadPendingPosts()
        try await open(live, "A")
        live.engineHasQueue = true

        put.answer(status: 404, body: notFound)
        await until("the dead session's send ended") { session.postTask == nil }
        XCTAssertEqual(session.openConversationID, "A", "the dead session left the chat")
        XCTAssertNil(session.notice)

        live.setForegroundActive(true)
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            .answer(status: 404, body: notFound)
        await until("the live session left A") { live.openConversationID == nil && live.postTask == nil }
        XCTAssertEqual(live.draft, "hi")
        XCTAssertEqual(try XCTUnwrap(live.pendingStore).load().map(\.phase), [.recovered])
    }

    /// A post in flight when the root discards the session is accepted: it
    /// is acknowledged, and the dead session neither reloads nor writes the
    /// shared cache.
    func testAPostInFlightAtTheDiscardThatSucceeds() async throws {
        let (session, store) = try makeSession()
        let (_, put) = try await sendHeld("hi", from: session)
        session.stopWatching()

        put.answer(status: 201, body: #"{"run_id":"run-1","run_state":"queued"}"#)
        await until("the dead session's send ended") { session.postTask == nil }

        XCTAssertTrue(try XCTUnwrap(session.pendingStore).load().isEmpty)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"), "the dead session reloaded")
        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    // MARK: - Helpers

    /// What the roots do when the chat reaches maxd again: the handover,
    /// the discard, a new session prepared from it, its start against a
    /// held engine that answers only the version, then the handover's rest.
    private func replace(_ session: ChatSession, store: ChatCacheStore) async throws -> ChatSession {
        let handover = session.handover()
        session.stopWatching()
        let successor = makeSuccessor(of: session, store: store)
        successor.prepare(replacing: handover)
        let starting = Task { _ = await successor.start() }
        try await held("GET /v1/version").answer(versionJSON)
        await settle(starting, "the replacement started")
        successor.finish(replacing: handover)
        return successor
    }

    /// A new session over the same stores with nothing handed over, as
    /// after the app was killed; its start answers the version and an
    /// empty chat list when it asks for one.
    private func startSuccessor(of session: ChatSession, store: ChatCacheStore) async throws -> ChatSession {
        let successor = makeSuccessor(of: session, store: store)
        let starting = Task { _ = await successor.start() }
        try await held("GET /v1/version").answer(versionJSON)
        Task { @MainActor in
            guard let list = await self.requests.next("GET /v1/conversations") else { return }
            list.answer("[]")
        }
        await settle(starting, "the successor started")
        return successor
    }

    /// Opens A and sends one message whose post maxd holds.
    private func sendHeld(_ text: String, from session: ChatSession) async throws -> (PendingChatSend, HeldRequest) {
        try await open(session, "A")
        await session.loadPendingPosts()
        session.engineHasQueue = true
        session.setDraft(text)
        await session.send(spoken: false, language: "en")
        let post = try XCTUnwrap(session.posts.first)
        session.setForegroundActive(true)
        let put = try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
        return (post, put)
    }
}
