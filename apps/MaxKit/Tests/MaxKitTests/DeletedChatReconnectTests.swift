import Foundation
import XCTest
@testable import MaxKit

/// The open chat was deleted on another device: every load or write of it
/// answers 404. Before task 363 the reload after a reconnect logged the
/// failure and kept the chat lost and read-only, and the next poll asked
/// again, for ever; an open or a send left the deleted chat on screen.
@MainActor
final class DeletedChatReconnectTests: StaleLoadTestCase {

    /// The reload finds A gone: one request for A, then B opens with the
    /// notice, A's cache and unsent message are gone, and the chat is live.
    func testAReconnectWhileTheOpenChatIsGoneOpensTheNewestRemainingChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let journal = try addUnsentMessage(to: session, in: "A")
        await loseConnection(session)

        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("B"))]")
        try await answerMode("B")
        try await answerMessages("B")
        await reload.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        assertLive(session)
        XCTAssertTrue(session.posts.isEmpty)
        XCTAssertTrue(try journal.load().isEmpty)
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

    /// The drawer's list was stale: opening A answers 404, so B, the
    /// newest remaining chat, opens with the notice and no failure line.
    func testOpeningAChatThatIsGoneOpensTheNewestRemainingChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "B")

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

    /// A send into A answers 404: B opens with the notice, and no "check
    /// this message" bubble or unsent message of A is left behind. The
    /// owner's words go back to the composer instead of being lost.
    func testASendIntoAChatThatIsGoneOpensTheNewestRemainingChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        session.engineHasQueue = true
        session.setDraft("hi")
        await session.send(spoken: false, language: "en")
        let post = try XCTUnwrap(session.posts.first)

        session.setForegroundActive(true)
        try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            .answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("B"))]")
        try await answerMode("B")
        try await answerMessages("B")
        await until("B opened and the send ended") {
            session.openConversationID == "B" && session.postTask == nil && !session.isLoading
        }

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertFalse(session.transcript.messages.contains { $0.needsSendReview })
        XCTAssertNil(session.transcript.failure)
        XCTAssertTrue(session.posts.isEmpty)
        XCTAssertNil(session.retryPost)
        XCTAssertEqual(session.draft, "hi")
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        assertLive(session)
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)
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

    /// maxd answers 500 three times: the reconnect stops asking, goes live
    /// for everything else and keeps A read-only with the error; "Try
    /// again" loads A again.
    func testAPersistentServerErrorStopsAfterThreeAttempts() async throws {
        try await assertStopsAfterThreeAttempts(status: 500, body: #"{"detail":"boom"}"#)
    }

    /// The same for an answer that does not decode.
    func testAnUndecodableAnswerStopsAfterThreeAttempts() async throws {
        try await assertStopsAfterThreeAttempts(status: 200, body: "{}")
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
        XCTAssertNil(session.unloadableChatError)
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

    // MARK: - Helpers

    private let notFound = #"{"detail":"conversation not found"}"#

    private func assertStopsAfterThreeAttempts(status: Int, body: String) async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)

        for _ in 0..<2 {
            try await reconnect(session, answering: status, body: body)
            XCTAssertEqual(session.connectionState, .lost)
            XCTAssertTrue(session.isReadOnly)
        }
        try await reconnect(session, answering: status, body: body)
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertTrue(session.isConnected)
        XCTAssertTrue(session.isReadOnly)
        XCTAssertNotNil(session.unloadableChatError)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A"])

        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"), "A was loaded a fourth time")

        let retry = Task { await session.retryUnloadableChat() }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(messagesJSON("A", text: "A at last"))
        await retry.value
        XCTAssertEqual(session.transcript.messages.map(\.text), ["A at last"])
        XCTAssertNil(session.unloadableChatError)
        assertLive(session)
        try await assertCache(store, holds: "A", texts: ["A at last"], after: session)
    }

    /// One reconnect whose reload of A gets this answer.
    private func reconnect(_ session: ChatSession, answering status: Int, body: String) async throws {
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await held("GET /v1/conversations/A/messages").answer(status: status, body: body)
        await reload.value
    }

    /// An unsent message of this chat, in the session and in its journal.
    private func addUnsentMessage(to session: ChatSession, in id: String) throws -> PendingChatStore {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
        let journal = PendingChatStore(directory: directory)
        let pending = PendingChatSend(
            id: UUID(), conversationID: id, text: "unsent", date: .now,
            spokenLanguage: nil, dictated: false, phase: .review
        )
        try journal.save(pending)
        session.pendingStore = journal
        session.posts = [pending]
        session.restorePendingBubbles()
        return journal
    }

    private func assertLive(_ session: ChatSession, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(session.connectionState, .live, file: file, line: line)
        XCTAssertTrue(session.isConnected, file: file, line: line)
        XCTAssertFalse(session.isReadOnly, file: file, line: line)
        XCTAssertNil(session.lastConnectionError, file: file, line: line)
    }
}
