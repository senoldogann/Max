import Foundation
import XCTest
@testable import MaxKit

/// The open chat was deleted on another device: every load of it answers
/// maxd's 404. Before task 363 the reload after a reconnect logged the
/// failure and kept the chat lost and read-only, and the next poll asked
/// again, for ever; an open left the deleted chat's error on screen. The
/// tests marked "review of PR 325" come from that review.
@MainActor
final class DeletedChatReconnectTests: DeletedChatTestCase {

    /// The reload finds A gone: one request for A, then B opens with the
    /// notice, A's cache is gone, and the chat is live. The chat turns live
    /// only once it has left A (review of PR 325, finding 1).
    func testAReconnectWhileTheOpenChatIsGoneOpensTheNewestRemainingChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        let list = try await held("GET /v1/conversations")
        XCTAssertFalse(session.isConnected, "live before the deleted chat was left")
        list.answer("[\(HeldEngine.conversationJSON("B"))]")
        try await answerMode("B")
        try await answerMessages("B")
        await reload.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        assertLive(session)
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)

        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"), "A was loaded again")
    }

    /// The same with no chat left: a new, empty chat, and no cache.
    func testAReconnectWhileTheOnlyChatIsGoneOpensANewChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
        await reload.value

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        assertLive(session)
        await session.cacheWrite?.value
        XCTAssertNil(try store.load())
    }

    /// The root replaces the session while it is still leaving the gone
    /// chat: the discarded session never polls or posts again (review of
    /// PR 325, finding 1, the reviewer's probe).
    func testADiscardedSessionNeverRestartsItsWatch() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let watchLike = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        _ = try await held("GET /v1/conversations")
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)

        // What the roots do when the chat reaches maxd again.
        watchLike.cancel()
        session.stopWatching()
        await watchLike.value

        XCTAssertNil(session.watchTask, "the discarded session started a new watch")
        XCTAssertFalse(session.acceptsPosts, "the discarded session accepts posts again")
        session.startNewConversation()
        XCTAssertNil(session.watchTask, "a new chat restarted the discarded session's watch")
        XCTAssertFalse(session.acceptsPosts)
    }

    /// The drawer's list was stale and no chat is open: opening A answers
    /// 404, so B, the newest remaining chat, opens with the notice.
    func testOpeningAChatThatIsGoneWithNoChatOpenOpensTheNewestRemainingChat() async throws {
        let (session, store) = try makeSession()

        let opening = Task { await session.open(conversationID: "A") }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations/A").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("B"))]")
        try await answerMode("B")
        try await answerMessages("B")
        await opening.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertNil(session.transcript.failure)
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        XCTAssertFalse(session.isLoading)
        assertLive(session)
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)
    }

    /// C is open and loaded when the owner opens A from a stale list: A
    /// answers 404, and C stays with the notice; nothing else loads
    /// (review of PR 325, finding 7).
    func testOpeningAChatThatIsGoneKeepsTheOpenChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "C")

        let opening = Task { await session.open(conversationID: "A") }
        // Both requests are in flight before either is answered: the open
        // asks for them side by side, and a failed messages answer cancels
        // the mode request when that has not been sent yet (found on the
        // merge queue, PR 799, under load).
        let messages = try await held("GET /v1/conversations/A/messages")
        let mode = try await held("GET /v1/conversations/A")
        messages.answer(status: 404, body: notFound)
        mode.answer(status: 404, body: notFound)
        await opening.value

        XCTAssertEqual(session.openConversationID, "C")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from C"])
        XCTAssertNil(session.transcript.failure)
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        XCTAssertFalse(session.isLoading)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chats were listed")
        assertLive(session)
        try await assertCache(store, holds: "C", texts: ["from C"], after: session)
    }

    /// A dropped connection during the reload still retries on the next
    /// poll and recovers.
    func testATransientReloadFailureRetriesOnTheNextPoll() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)

        let first = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").fail(.notConnectedToInternet)
        await first.value
        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertTrue(session.isReadOnly)

        let second = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(messagesJSON("A", text: "A again"))
        await second.value
        XCTAssertEqual(session.transcript.messages.map(\.text), ["A again"])
        assertLive(session)
        XCTAssertNil(session.notice)
    }

    /// A 404 that is not maxd's answer for a missing chat, such as a route
    /// an older engine does not have, never leaves the chat: it counts as
    /// any other failing answer (review of PR 325, finding 3).
    func testANotFoundWithoutMaxdsDetailDoesNotLeaveTheChat() async throws {
        try await assertGivesUpAfterThreeAttempts(status: 404, body: #"{"detail":"Not Found"}"#)
    }

    /// maxd answers 500 three times: the reconnect stops asking and goes
    /// live, which hands the chat to the roots' normal start.
    func testAPersistentServerErrorStopsAfterThreeAttempts() async throws {
        try await assertGivesUpAfterThreeAttempts(status: 500, body: #"{"detail":"boom"}"#)
    }

    /// The same for an answer that does not decode.
    func testAnUndecodableAnswerStopsAfterThreeAttempts() async throws {
        try await assertGivesUpAfterThreeAttempts(status: 200, body: "{}")
    }

    /// A success between failures clears the count: two failures, a
    /// success, then one more failure keeps retrying.
    func testASuccessfulReloadClearsTheFailureCount() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        for _ in 0..<2 {
            try await reconnect(session, answering: 500, body: #"{"detail":"boom"}"#)
        }
        let success = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await answerMessages("A")
        await success.value
        assertLive(session)

        await loseConnection(session)
        try await reconnect(session, answering: 500, body: #"{"detail":"boom"}"#)
        XCTAssertEqual(session.connectionState, .lost)
    }

    /// Two failures, then a return that reloads nothing because a reply
    /// runs; the next loss starts a fresh count, so one more failure keeps
    /// retrying (review of PR 325, finding 5).
    func testGoingLostClearsTheFailureCount() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        for _ in 0..<2 {
            try await reconnect(session, answering: 500, body: #"{"detail":"boom"}"#)
        }
        var running = session.transcript
        running.isRunning = true
        session.transcript = running
        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        XCTAssertEqual(session.connectionState, .live)
        running.isRunning = false
        session.transcript = running

        await loseConnection(session)
        try await reconnect(session, answering: 500, body: #"{"detail":"boom"}"#)
        XCTAssertEqual(session.connectionState, .lost)
    }

    /// The reload for A is in flight when the owner opens B; A's 404 then
    /// arrives and changes nothing: no notice, no list, B and its cache stay.
    func testAStaleNotFoundForAChatAlreadyLeftChangesNothing() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        let reloadA = try await held("GET /v1/conversations/A/messages")
        try await open(session, "B")

        reloadA.answer(status: 404, body: notFound)
        await reload.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertNil(session.notice)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the stale 404 listed the chats")
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)
    }

    /// The reply stream of a run in A answers 404 "run not found" because
    /// A was deleted with it: the chat's own load confirms the deletion and
    /// the chat is left (review round 2, item 4).
    func testARunEventsNotFoundLeavesAChatThatIsGone() async throws {
        let (session, _) = try makeSession()
        try await openRunningAnsweringNotFound(session)
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
        await until("A was left") { session.openConversationID == nil && session.replyTask == nil }

        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
    }

    /// The same 404 for a run of a chat that still exists: the load answers,
    /// and the chat stays (review round 2, item 4).
    func testARunEventsNotFoundKeepsAChatThatStillExists() async throws {
        let (session, _) = try makeSession()
        try await openRunningAnsweringNotFound(session)
        try await held("GET /v1/conversations/A/messages").answer(messagesJSON("A", text: "from A"))
        await until("the reply ended") { session.replyTask == nil }

        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertNil(session.notice)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chats were listed")
    }

    /// A second return starts while the first is still leaving the gone
    /// chat: it does nothing, so A is loaded once and the notice set once
    /// (review round 2, item 8).
    func testASecondReturnWhileTheFirstIsLeavingDoesNothing() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let first = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        let list = try await held("GET /v1/conversations")

        let second = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        await settle(second, "the second return ended")
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"), "A was loaded twice")

        list.answer("[]")
        await settle(first, "the first return ended")
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        assertLive(session)
    }

    /// The chat starts while maxd cannot be reached, with A cached; A was
    /// deleted meanwhile. The watch's first poll finds maxd and the reload
    /// answers 404: the chat leaves A and turns connected, so the root
    /// reconnects. Before PR 325 the step returned and the chat stayed
    /// read-only on A for as long as the app ran (task 490).
    func testAChatThatStartsOfflineLeavesItsDeletedCachedChatOnTheFirstPoll() async throws {
        let (session, store) = try makeSession()
        try store.save(cachedChat("A", text: "cached A", scope: session.client.pendingChatScope()))
        session.setForegroundActive(true)

        let starting = Task { _ = await session.start() }
        for key in ["GET /v1/version", "GET /v1/conversations", "GET /v1/conversations/A/messages"] {
            try await held(key).fail(.notConnectedToInternet)
        }
        await settle(starting, "the start ended")
        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertTrue(session.isReadOnly)
        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["cached A"])

        // The watch's first poll: maxd answers, and the reload of A finds it gone.
        try await held("GET /v1/version").answer(versionJSON)
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        // Either the step leaves A and lists the chats, or it ended and
        // the watch polls again.
        await until("the step left A or the watch polled again") {
            self.requests.hasArrived("GET /v1/conversations") || self.requests.hasArrived("GET /v1/version")
        }
        XCTAssertTrue(requests.hasArrived("GET /v1/conversations"), "the step from lost to live kept A")
        if requests.hasArrived("GET /v1/conversations") {
            try await held("GET /v1/conversations").answer("[]")
            await until("the chat turned connected") { session.isConnected }
        }

        XCTAssertNil(session.openConversationID)
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        assertLive(session)
        await session.cacheWrite?.value
        XCTAssertNil(try store.load())
    }

    // MARK: - Helpers

    /// A cache on disk naming one chat with one owner message, written by
    /// the pairing `scope`.
    private func cachedChat(_ id: String, text: String, scope: String) -> ChatCache {
        let message = MessageOut(
            id: String(repeating: id.lowercased(), count: 32), conversationID: id, role: "user",
            text: text, createdAt: "2026-12-11T01:00:00Z", failure: nil
        )
        return ChatCache(
            version: ChatCache.currentVersion, scope: scope, conversationID: id, messages: [message],
            savedAt: Date(timeIntervalSince1970: 1_800_000_000)
        )
    }

    /// Three reloads that fail with this answer, then live with the chat
    /// still on screen and writable, and no fourth reload.
    private func assertGivesUpAfterThreeAttempts(status: Int, body: String) async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)

        for _ in 0..<2 {
            try await reconnect(session, answering: status, body: body)
            XCTAssertEqual(session.connectionState, .lost)
            XCTAssertTrue(session.isReadOnly)
        }
        try await reconnect(session, answering: status, body: body)
        assertLive(session)
        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A"])
        XCTAssertNil(session.notice)

        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"), "A was loaded a fourth time")
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chats were listed")
    }

    /// Opens A with a reply running, and answers its event stream with
    /// maxd's 404 for a run it does not have.
    private func openRunningAnsweringNotFound(_ session: ChatSession) async throws {
        let opening = Task { await session.open(conversationID: "A") }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(
            HeldEngine.runningMessagesJSON(
                conversationID: "A", text: "from A", hexID: String(repeating: "a", count: 32), runID: "run-a"
            )
        )
        await opening.value
        try await held("GET /v1/runs/run-a/events").answer(status: 404, body: #"{"detail":"run not found"}"#)
    }
}
