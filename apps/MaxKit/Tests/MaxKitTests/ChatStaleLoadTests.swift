import Foundation
import XCTest
@testable import MaxKit

/// A chat load that finishes late never overwrites the conversation open
/// now, on screen or in the disk cache. Found in the owner's hardening pass
/// (task 348, findings 2 and 7): `open`, `start`, the reload after a
/// reconnect, the reopen after a delete and the first send's conversation
/// creation each applied their result after an await without checking that
/// the same selection was still current.
@MainActor
final class ChatStaleLoadTests: StaleLoadTestCase {

    /// A, B and C opened quickly, answered C, A, B: C stays, and so does
    /// its cache. Before the fix the last answer to arrive won.
    func testTheLatestOpenWinsWhenAnswersArriveOutOfOrder() async throws {
        let (session, store) = try makeSession()
        let openA = Task { await session.open(conversationID: "A") }
        let messagesA = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")
        let openB = Task { await session.open(conversationID: "B") }
        let messagesB = try await held("GET /v1/conversations/B/messages")
        try await answerMode("B")
        let openC = Task { await session.open(conversationID: "C") }
        let messagesC = try await held("GET /v1/conversations/C/messages")
        try await answerMode("C")

        messagesC.answer(messagesJSON("C", text: "from C"))
        await openC.value
        messagesA.answer(messagesJSON("A", text: "from A"))
        await openA.value
        messagesB.answer(messagesJSON("B", text: "from B"))
        await openB.value

        XCTAssertEqual(session.openConversationID, "C")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from C"])
        XCTAssertFalse(session.isLoading)
        try await assertCache(store, holds: "C", texts: ["from C"], after: session)
    }

    /// The reload after maxd came back is in flight for A when the owner
    /// opens B. Before the fix A's messages replaced B's on screen and were
    /// cached under B's id.
    func testAReconnectReloadForTheOldChatLeavesTheNewChatAlone() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        let reloadA = try await held("GET /v1/conversations/A/messages")

        try await open(session, "B")
        reloadA.answer(messagesJSON("A", text: "A again"))
        await reload.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertEqual(session.connectionState, .live)
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)
    }

    /// A's open fails with a lost connection after B opened. Before the fix
    /// B showed A's error and was marked lost.
    func testAStaleFailureNeitherShowsOnNorLosesTheNewChat() async throws {
        let (session, _) = try makeSession()
        let openA = Task { await session.open(conversationID: "A") }
        let messagesA = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")
        try await open(session, "B")

        messagesA.fail(.notConnectedToInternet)
        await openA.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertNil(session.transcript.failure)
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertTrue(session.isConnected)
        XCTAssertFalse(session.isReadOnly)
        XCTAssertNil(session.lastConnectionError)
    }

    /// A reply starts running while the reconnect reload is in flight.
    /// Before the fix the stored messages replaced the running transcript.
    func testAReconnectReloadLeavesATranscriptThatStartedRunning() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        let reloadA = try await held("GET /v1/conversations/A/messages")

        var running = session.transcript
        running.isRunning = true
        session.transcript = running
        reloadA.answer(messagesJSON("A", text: "stored later"))
        await reload.value

        XCTAssertTrue(session.transcript.isRunning)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A"])
        XCTAssertEqual(session.connectionState, .live)
    }

    /// An unsent message of A stays A's: through a reload, through a stale
    /// reload while B opens, and back when A opens again; never cached.
    func testAPendingMessageSurvivesAReloadAndASwitch() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let pending = PendingChatSend(
            id: UUID(), conversationID: "A", text: "unsent", date: .now,
            spokenLanguage: nil, dictated: false, phase: .review
        )
        session.posts = [pending]
        session.restorePendingBubbles()
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "unsent"])

        await loseConnection(session)
        let reload = Task { await session.applyConnectionSignal(.reachable, error: nil, saveCache: true) }
        try await answerMessages("A")
        await reload.value
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "unsent"])

        await loseConnection(session)
        let staleReload = Task {
            await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)
        }
        let reloadA = try await held("GET /v1/conversations/A/messages")
        try await open(session, "B")
        reloadA.answer(messagesJSON("A", text: "from A"))
        await staleReload.value
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])

        try await open(session, "A")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "unsent"])
        XCTAssertEqual(session.posts.map(\.id), [pending.id])
        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    /// Two opens overlap and the older answers first: the chat keeps
    /// loading until the newer one ends. Before the fix the first answer
    /// to arrive cleared it.
    func testLoadingLastsUntilTheLatestOpenEnds() async throws {
        let (session, _) = try makeSession()
        let openA = Task { await session.open(conversationID: "A") }
        let messagesA = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")
        let openB = Task { await session.open(conversationID: "B") }
        let messagesB = try await held("GET /v1/conversations/B/messages")
        try await answerMode("B")
        XCTAssertTrue(session.isLoading)

        messagesA.answer(messagesJSON("A", text: "from A"))
        await openA.value
        XCTAssertTrue(session.isLoading)
        XCTAssertNil(session.openConversationID)

        messagesB.answer(messagesJSON("B", text: "from B"))
        await openB.value
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.openConversationID, "B")
    }

    /// The cold start fails with a lost engine after the owner opened B.
    /// Before the fix B was marked lost and showed the start's error.
    func testAStaleStartLeavesTheChatOpenedMeanwhile() async throws {
        let (session, _) = try makeSession()
        let starting = Task { await session.start() }
        let version = try await held("GET /v1/version")
        let list = try await held("GET /v1/conversations")
        try await open(session, "B")

        version.fail(.notConnectedToInternet)
        list.fail(.notConnectedToInternet)
        _ = await starting.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertNil(session.transcript.failure)
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertTrue(session.isConnected)
        XCTAssertFalse(session.isLoading)
    }

    /// The open chat is deleted, and the owner opens B while the list that
    /// picks its replacement loads. Before the fix B was replaced.
    func testTheReopenAfterADeleteLeavesAChatOpenedMeanwhile() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let deleting = Task { await session.conversationWasDeleted(id: "A") }
        let list = try await held("GET /v1/conversations")
        try await open(session, "B")

        list.answer("[]")
        await deleting.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
    }

    /// The first send of a new chat creates its conversation; the owner
    /// opens B meanwhile. Before the fix the new conversation's id replaced
    /// B's under B's transcript, and the message was queued into it.
    func testAConversationCreatedAfterASwitchIsNotAdopted() async throws {
        let (session, store) = try makeSession()
        session.setDraft("hi")
        let sending = Task { await session.send(spoken: false, language: "en") }
        let create = try await held("POST /v1/conversations")
        try await open(session, "B")

        create.answer(HeldEngine.conversationJSON("N"))
        // The created chat belongs to nobody now, so it is deleted on
        // maxd instead of staying as an empty row (task 356).
        try await held("DELETE /v1/conversations/N").answer(status: 204, body: "")
        await sending.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertEqual(session.draft, "hi")
        XCTAssertTrue(session.posts.isEmpty)
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)
    }

    /// A, B and C opened quickly, answered B, C, A: C stays, and only C's
    /// answer ends the loading. B's answer, which came first, changes nothing.
    func testOnlyTheLatestOpenEndsLoadingWhenAnswersArriveBCA() async throws {
        let (session, store) = try makeSession()
        let openA = Task { await session.open(conversationID: "A") }
        let messagesA = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")
        let openB = Task { await session.open(conversationID: "B") }
        let messagesB = try await held("GET /v1/conversations/B/messages")
        try await answerMode("B")
        let openC = Task { await session.open(conversationID: "C") }
        let messagesC = try await held("GET /v1/conversations/C/messages")
        try await answerMode("C")

        messagesB.answer(messagesJSON("B", text: "from B"))
        await openB.value
        XCTAssertTrue(session.isLoading)
        XCTAssertNil(session.openConversationID)

        messagesC.answer(messagesJSON("C", text: "from C"))
        await openC.value
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.openConversationID, "C")

        messagesA.answer(messagesJSON("A", text: "from A"))
        await openA.value
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.openConversationID, "C")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from C"])
        try await assertCache(store, holds: "C", texts: ["from C"], after: session)
    }

    /// The same chat opened twice quickly, the first answer arriving first:
    /// it is stale and leaves the chat loading; the second one applies.
    func testTheSecondOpenOfTheSameChatAppliesWhenTheFirstAnswersFirst() async throws {
        let (session, store) = try makeSession()
        let first = Task { await session.open(conversationID: "A") }
        let firstMessages = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")
        let second = Task { await session.open(conversationID: "A") }
        let secondMessages = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")

        firstMessages.answer(messagesJSON("A", text: "first answer"))
        await first.value
        XCTAssertTrue(session.isLoading)
        XCTAssertNil(session.openConversationID)

        secondMessages.answer(messagesJSON("A", text: "second answer"))
        await second.value
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.openConversationID, "A")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["second answer"])
        try await assertCache(store, holds: "A", texts: ["second answer"], after: session)
    }

    /// The same, the second answer arriving first: it applies at once, and
    /// the first one, stale when it ends, leaves the screen and the flag alone.
    func testTheSecondOpenOfTheSameChatAppliesWhenItAnswersFirst() async throws {
        let (session, store) = try makeSession()
        let first = Task { await session.open(conversationID: "A") }
        let firstMessages = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")
        let second = Task { await session.open(conversationID: "A") }
        let secondMessages = try await held("GET /v1/conversations/A/messages")
        try await answerMode("A")

        secondMessages.answer(messagesJSON("A", text: "second answer"))
        await second.value
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["second answer"])

        firstMessages.answer(messagesJSON("A", text: "first answer"))
        await first.value
        XCTAssertFalse(session.isLoading)
        XCTAssertEqual(session.transcript.messages.map(\.text), ["second answer"])
        try await assertCache(store, holds: "A", texts: ["second answer"], after: session)
    }

    /// The open chat A is deleted while B, chosen by the owner, is still
    /// loading. B wins: the delete neither lists the chats nor replaces the
    /// selection, and B's answer lands on screen and in the cache. A is gone
    /// from the cache and its unsent messages are dropped.
    func testDeletingTheOpenChatKeepsASelectionAlreadyInFlight() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        let openB = Task { await session.open(conversationID: "B") }
        await until("B is being selected") { session.selectingConversationID == "B" }
        await session.conversationWasDeleted(id: "A")
        let messagesB = try await held("GET /v1/conversations/B/messages")
        try await answerMode("B")

        messagesB.answer(messagesJSON("B", text: "from B"))
        await openB.value

        XCTAssertEqual(session.openConversationID, "B")
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from B"])
        XCTAssertFalse(session.isLoading)
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the delete listed the chats")
        try await assertCache(store, holds: "B", texts: ["from B"], after: session)
    }
}
