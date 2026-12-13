import Foundation
import XCTest
@testable import MaxKit

/// The open chat A is deleted while the owner's selection of B is in
/// flight, and B's open then fails (task 348, re-check 2, finding 1): the
/// deleted chat must not stay on screen with a working composer, whatever
/// the failure. The session leaves it the way it leaves a deleted open chat
/// with no selection in flight, also when the owner made another selection
/// between the delete and the failure (re-check 3, finding 1).
@MainActor
final class ChatDeletedDuringSelectionTests: StaleLoadTestCase {

    /// B's open answers 500: the newest remaining chat opens in A's place,
    /// B's failure is logged, not shown on that chat, and the composer
    /// sends into it, never into A.
    func testAFailedSelectionLeavesTheOpenChatDeletedMeanwhile() async throws {
        let (session, store) = try makeSession()
        let (openB, messagesB) = try await deleteAWhileOpeningB(session)

        messagesB.answer(status: 500, body: #"{"detail":"boom"}"#)
        if await reopenAfterDeleteStarted(session) {
            try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("C"))]")
            try await answerOpen("C")
        }
        await openB.value

        XCTAssertNotEqual(session.openConversationID, "A", "the deleted chat stayed open")
        XCTAssertEqual(session.openConversationID, "C")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from C"])
        XCTAssertNil(session.transcript.failure)
        XCTAssertFalse(session.isLoading)
        XCTAssertFalse(session.isReadOnly)
        await assertComposerSends(session, into: "C")
        try await assertCache(store, holds: "C", texts: ["from C"], after: session)
    }

    /// B's open loses the connection: the chat list cannot load either, so
    /// a new chat opens, offline, and the deleted chat is not cached again.
    /// When maxd comes back the new chat goes live without reloading A, and
    /// the composer creates a conversation of its own instead of posting
    /// into A.
    func testASelectionThatLosesTheConnectionLeavesTheOpenChatDeletedMeanwhile() async throws {
        let (session, store) = try makeSession()
        let (openB, messagesB) = try await deleteAWhileOpeningB(session)

        messagesB.fail(.notConnectedToInternet)
        if await reopenAfterDeleteStarted(session) {
            try await held("GET /v1/conversations").fail(.notConnectedToInternet)
        }
        await openB.value

        XCTAssertNotEqual(session.openConversationID, "A", "the deleted chat stayed open")
        XCTAssertTrue(session.transcript.messages.isEmpty)
        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertFalse(session.isLoading)
        await session.cacheWrite?.value
        XCTAssertNotEqual(try store.load()?.conversationID, "A", "the deleted chat was cached again")

        let reconnect = Task {
            await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        }
        await until("maxd is back, or A is reloaded") {
            session.connectionState == .live
                || self.requests.hasArrived("GET /v1/conversations/A/messages")
        }
        if requests.hasArrived("GET /v1/conversations/A/messages") {
            // maxd answers a deleted chat's messages with 404.
            try await held("GET /v1/conversations/A/messages")
                .answer(status: 404, body: #"{"detail":"not found"}"#)
        }
        await reconnect.value

        XCTAssertEqual(session.connectionState, .live, "the deleted chat keeps the session read-only")
        XCTAssertFalse(session.isReadOnly)
        XCTAssertNotEqual(session.openConversationID, "A")
        session.setDraft("after the reconnect")
        let sending = Task { await session.send(spoken: false, language: "en") }
        if session.openConversationID == nil {
            try await held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
        }
        await sending.value
        XCTAssertEqual(session.posts.map(\.conversationID), ["N"])
    }

    /// B is gone on maxd too, deleted on another device: B leaves with the
    /// notice, and A, deleted here, leaves as well; the newest remaining
    /// chat opens.
    func testASelectionOfAChatGoneElsewhereLeavesTheOpenChatDeletedMeanwhile() async throws {
        let (session, _) = try makeSession()
        let (openB, messagesB) = try await deleteAWhileOpeningB(session)

        messagesB.answer(status: 404, body: #"{"detail":"conversation not found"}"#)
        if await reopenAfterDeleteStarted(session) {
            try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("C"))]")
            try await answerOpen("C")
        }
        await openB.value

        XCTAssertNotEqual(session.openConversationID, "A", "the deleted chat stayed open")
        XCTAssertEqual(session.openConversationID, "C")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from C"])
        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
        XCTAssertFalse(session.isLoading)
        await assertComposerSends(session, into: "C")
    }

    /// The owner selects C after the delete, before B answers, and C's open
    /// answers 500: the record of the deleted chat outlives the newer
    /// selection, so the newest remaining chat still opens in A's place and
    /// C's failure is not shown on the deleted chat.
    func testASecondSelectionMadeAfterTheDeleteStillLeavesTheDeletedChat() async throws {
        let (session, store) = try makeSession()
        let (openB, messagesB) = try await deleteAWhileOpeningB(session)
        let openC = Task { await session.open(conversationID: "C") }
        await until("C is being selected") { session.selectingConversationID == "C" }
        messagesB.answer(messagesJSON("B", text: "from B"))
        await openB.value
        try await answerMode("C")

        try await held("GET /v1/conversations/C/messages")
            .answer(status: 500, body: #"{"detail":"boom"}"#)
        if await reopenAfterDeleteStarted(session) {
            try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("D"))]")
            try await answerOpen("D")
        }
        await openC.value

        XCTAssertNotEqual(session.openConversationID, "A", "the deleted chat stayed open")
        XCTAssertEqual(session.openConversationID, "D")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from D"])
        XCTAssertNil(session.transcript.failure, "C's failure shows on the open chat")
        XCTAssertFalse(session.isLoading)
        XCTAssertFalse(session.isReadOnly)
        await assertComposerSends(session, into: "D")
        try await assertCache(store, holds: "D", texts: ["from D"], after: session)
    }

    /// Opens A, starts opening B and deletes A while B loads, the delete's
    /// order fixed by waiting for B's selection. Returns the open of B and
    /// its held messages request; B's approval mode is already answered.
    private func deleteAWhileOpeningB(
        _ session: ChatSession
    ) async throws -> (Task<Void, Never>, HeldRequest) {
        try await open(session, "A")
        let openB = Task { await session.open(conversationID: "B") }
        await until("B is being selected") { session.selectingConversationID == "B" }
        await session.conversationWasDeleted(id: "A")
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the delete listed the chats")
        try await answerMode("B")
        return (openB, try await held("GET /v1/conversations/B/messages"))
    }

    /// Waits until B's failed open either ended or started the reopen
    /// after a delete, and says which: true when the chats are being listed.
    private func reopenAfterDeleteStarted(_ session: ChatSession) async -> Bool {
        await until("B's open ended, or the chats are listed") {
            !session.isLoading || self.requests.hasArrived("GET /v1/conversations")
        }
        return requests.hasArrived("GET /v1/conversations")
    }

    /// Answers the open the reopen after a delete started for this chat.
    private func answerOpen(_ id: String) async throws {
        try await answerMode(id)
        try await answerMessages(id)
    }

    /// Sends one message from the composer and checks which conversation
    /// it is queued for.
    private func assertComposerSends(_ session: ChatSession, into id: String) async {
        session.setDraft("after the delete")
        await session.send(spoken: false, language: "en")
        XCTAssertEqual(session.posts.map(\.conversationID), [id], "the composer sent into another chat")
    }
}
