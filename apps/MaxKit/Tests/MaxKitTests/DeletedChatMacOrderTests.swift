import Foundation
import XCTest
@testable import MaxKit

/// The Mac's swap in the Mac's own order (`connectAsMac`): the start's last
/// flush creates a post task for the entry it loaded, and `finish` runs
/// before that task does. Found in review round 6 of PR 325 (finding 1):
/// the task posted its own copy of an entry the owner had sent or cleared
/// on the old session meanwhile, wrote it back to the journal, and the next
/// start offered the text again. An entry is posted, saved or restored only
/// if the live queue holds it, not held, when it is used.
@MainActor
final class DeletedChatMacOrderTests: DeletedChatTestCase {

    /// The owner empties the old composer during the connect: the start's
    /// post task posts nothing, the journal stays empty, and neither this
    /// session nor the next start brings the text back.
    func testTextClearedDuringTheMacConnectIsNotPostedByTheStartsTask() async throws {
        try await clearDuringTheMacConnect { $0.answer(status: 404, body: self.notFound) }
    }

    /// The same, where a post of the cleared entry would fail with a 500.
    func testTextClearedDuringTheMacConnectStaysGoneWhenThePostWouldFailOtherwise() async throws {
        try await clearDuringTheMacConnect { $0.answer(status: 500, body: #"{"detail":"engine error"}"#) }
    }

    /// The same, where a post of the cleared entry would lose the connection.
    func testTextClearedDuringTheMacConnectStaysGoneWhenThePostWouldLoseTheConnection() async throws {
        try await clearDuringTheMacConnect { $0.fail(.cannotConnectToHost) }
    }

    /// The owner sends "hi" from the old session during the connect: the
    /// start's post task does not post it into A, nothing offers it again,
    /// the journal holds only the sent message, and maxd received it once.
    /// The new session stays on the deleted chat A until a reload finds it
    /// gone (task 379: `finish` does not follow the old session into N).
    func testTextSentDuringTheMacConnectIsNotPostedByTheStartsTask() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        let journal = try XCTUnwrap(session.pendingStore)
        answerEveryVersionCheck()
        let successor = try await connectAsMac(session, store: store, recoveringOn: put, entry: post) {
            session.dismissNotice()
            let sending = Task { await session.send(spoken: false, language: "en") }
            try await self.held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
            await self.settle(sending, "the old session's send ended")
        }
        let putKey = "PUT /v1/conversations/A/messages/\(post.id.uuidString)"
        await until("the start's post task ended or posted") {
            successor.postTask == nil || self.requests.hasArrived(putKey)
        }
        XCTAssertFalse(requests.hasArrived(putKey), "the start's task posted the sent entry")
        XCTAssertEqual(try journal.load().map(\.conversationID), ["N"], "the sent entry is back on disk")
        XCTAssertEqual(successor.draft, "", "the sent text came back")
        XCTAssertNil(successor.notice, "a notice follows the sent text")
        if requests.hasArrived(putKey) {
            try await held(putKey).answer(status: 404, body: notFound)
            await until("the new session handled its 404") {
                successor.postTask == nil || self.requests.hasArrived("GET /v1/conversations")
            }
            XCTAssertEqual(try journal.load().map(\.conversationID), ["N"], "the sent entry stays on disk after the 404")
            if requests.hasArrived("GET /v1/conversations") {
                // On the Mac the list holds N, the newest chat, and N holds
                // the sent message, under an ID maxd could have given it.
                try await held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("N"))]")
                try await answerMode("N")
                try await held("GET /v1/conversations/N/messages").answer(
                    HeldEngine.messagesJSON(conversationID: "N", text: "hi", hexID: String(repeating: "e", count: 32))
                )
            }
            await until("the new session left A") { successor.postTask == nil }
        }
        // Where the owner lands: still on the deleted chat A until a reload
        // finds it gone, task 379's known state.
        XCTAssertEqual(successor.openConversationID, "A", "the new session left A")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds an entry to post")
        // The bug: the queued bubble the start drew for the entry stayed on
        // A, where nothing sends or follows it, and the next cache write
        // saved it as one of A's messages.
        XCTAssertFalse(
            successor.transcript.messages.contains { $0.id == post.id },
            "the sent entry's queued bubble stays on A"
        )
        successor.writeCache()
        await successor.cacheWrite?.value
        XCTAssertEqual(try store.load()?.conversationID, "A", "the cache read back is not A's")
        XCTAssertEqual(
            try store.load()?.messages.contains { $0.text == post.text }, false,
            "the sent entry is cached as one of A's messages"
        )

        let later = makeSuccessor(of: successor, store: store)
        await later.loadPendingPosts()
        XCTAssertFalse(later.posts.contains { $0.id == post.id }, "the next start loads the sent entry")
        let sent = try XCTUnwrap(journal.load().first { $0.conversationID == "N" })
        XCTAssertEqual(sent.text, "hi")
        let sentKey = "PUT /v1/conversations/N/messages/\(sent.id.uuidString)"
        _ = try await held(sentKey)
        XCTAssertNotNil(session.postTask, "the post maxd received is not the old session's")
        XCTAssertFalse(requests.hasArrived(sentKey), "the sent message was posted twice")
    }

    /// The owner does nothing during the connect: the entry the old draft
    /// holds is handed over, and the start's post task does not post it;
    /// its journal entry stays marked recovered.
    func testHeldTextIsNotPostedByTheStartsTask() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        let journal = try XCTUnwrap(session.pendingStore)
        answerEveryVersionCheck()
        let successor = try await connectAsMac(session, store: store, recoveringOn: put, entry: post) {}

        let putKey = "PUT /v1/conversations/A/messages/\(post.id.uuidString)"
        await until("the start's post task ended or posted") {
            successor.postTask == nil || self.requests.hasArrived(putKey)
        }
        XCTAssertFalse(requests.hasArrived(putKey), "the held entry was posted")
        XCTAssertEqual(try journal.load().map(\.isRecovered), [true], "the held entry lost its recovered mark")
        XCTAssertEqual(successor.draft, "hi")
        XCTAssertEqual(successor.notice, .chatDeletedElsewhereWithUnsentText)
    }

    /// maxd accepts the entry after `finish` removed its bubble (review
    /// round 8, item 1): the new session's post of the entry is in flight,
    /// the old session gets its 404, recovers the text and sends it into a
    /// new chat N, `finish` takes the entry and its bubble away, and then
    /// the post answers 201 with a running run. The accepted message comes
    /// back with its run from the chat's stored messages, and its reply is
    /// followed.
    func testAnAcceptedPostAfterTheFinishComesBackWithItsRunAndReply() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        answerEveryVersionCheck()
        var heldPut: HeldRequest?
        // The Mac's own order never has the post in flight at `finish`
        // (`finish` runs before the start's post task does), so this uses
        // the pause before `finish` that the helper models.
        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { successor in
            // The start opens the chat it carried, A, then its flush posts
            // the entry, and that post stays unanswered through `finish`.
            try await self.answerCarriedChat("A")
            await self.until("the new session opened A") { successor.openConversationID == "A" }
            heldPut = try await self.held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            put.answer(status: 404, body: self.notFound)
            await self.until("the old session recovered the text") {
                session.draft == "hi" && session.postTask == nil
            }
            // The old session sends the recovered text into a new chat N, so
            // by the second handover the entry is one it acknowledged.
            let sending = Task { await session.send(spoken: false, language: "en") }
            try await self.held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
            await self.settle(sending, "the old session's send ended")
        }
        XCTAssertEqual(successor.openConversationID, "A")
        XCTAssertTrue(successor.posts.isEmpty, "the acknowledged entry stays in the queue")
        XCTAssertFalse(
            successor.transcript.messages.contains { $0.id == post.id },
            "`finish` kept the bubble of the acknowledged entry"
        )

        let newPut = try XCTUnwrap(heldPut, "the new session's post never arrived")
        newPut.answer(status: 201, body: #"{"run_id":"run-1","run_state":"running"}"#)
        let hex = post.id.uuidString.replacingOccurrences(of: "-", with: "")
        try await held("GET /v1/conversations/A/messages").answer(
            HeldEngine.runningMessagesJSON(conversationID: "A", text: "hi", hexID: hex, runID: "run-1")
        )
        await until("the new session's post ended") { successor.postTask == nil }
        let accepted = try XCTUnwrap(
            successor.transcript.messages.first { $0.id == post.id },
            "the accepted message did not come back from the chat"
        )
        XCTAssertEqual(accepted.runID, "run-1", "the accepted message has no run")
        XCTAssertEqual(accepted.runState?.isUnfinished, true, "the accepted message's run is not running")
        let events = try await held("GET /v1/runs/run-1/events")
        events.openStream()
        XCTAssertNotNil(successor.replyTask, "nothing follows the accepted message's reply")
        events.send(HeldEngine.eventFrame(id: 1, json: #"{"type":"done"}"#))
        // The end of the run refetches the chat; answer it so nothing waits.
        try await held("GET /v1/conversations/A/messages").answer(
            HeldEngine.stateMessagesJSON(
                conversationID: "A", text: "hi", hexID: hex, runID: "run-1", runState: "done"
            )
        )
        await until("the reply ended") { successor.replyTask == nil }
        XCTAssertEqual(
            successor.transcript.messages.first { $0.id == post.id }?.runState?.isUnfinished, false,
            "the refetched message still looks unfinished"
        )
    }

    // MARK: - Helpers

    /// The cleared variant: `answerPost` answers a post of the cleared
    /// entry, which only a build that posts it sends.
    private func clearDuringTheMacConnect(answerPost: (HeldRequest) -> Void) async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        let journal = try XCTUnwrap(session.pendingStore)
        answerEveryVersionCheck()
        let successor = try await connectAsMac(session, store: store, recoveringOn: put, entry: post) {
            session.dismissNotice()
            session.setDraft("")
        }
        XCTAssertFalse(successor.posts.contains { $0.id == post.id }, "finish kept the cleared entry")

        let putKey = "PUT /v1/conversations/A/messages/\(post.id.uuidString)"
        await until("the start's post task ended or posted") {
            successor.postTask == nil || self.requests.hasArrived(putKey)
        }
        XCTAssertFalse(requests.hasArrived(putKey), "the start's task posted the cleared entry")
        XCTAssertTrue(try journal.load().isEmpty, "the cleared entry is back on disk while posted")
        if requests.hasArrived(putKey) {
            answerPost(try await held(putKey))
            await until("the new session handled the answer") {
                successor.postTask == nil || self.requests.hasArrived("GET /v1/conversations")
            }
            XCTAssertTrue(try journal.load().isEmpty, "the cleared entry stays on disk after the answer")
            if requests.hasArrived("GET /v1/conversations") {
                try await held("GET /v1/conversations").answer("[]")
            }
            await until("the new session's post ended") { successor.postTask == nil }
        }
        XCTAssertEqual(successor.draft, "", "the cleared text came back")
        XCTAssertNil(successor.retryPost, "the cleared entry waits for review")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds the cleared entry")
        try await assertNextStartBringsNothingBack(after: successor, store: store, entry: post)
    }

    /// The Mac's connect while the old session's post of the entry is held:
    /// once the start read the journal, that post gets the 404 and the old
    /// session recovers the text, `ownerActs` runs on it, and then the start's round is answered
    /// with A, the chat the old session had open: the start carries that
    /// chat, so it reads A's messages and A itself and never the chat list
    /// (task 379, item 1). Returns once the connect ended.
    private func connectAsMac(
        _ session: ChatSession, store: ChatCacheStore, recoveringOn put: HeldRequest,
        entry post: PendingChatSend, ownerActs: () async throws -> Void
    ) async throws -> ChatSession {
        let (successor, connecting) = connectAsMac(session, store: store)
        await until("the start read the journal") { successor.posts.contains { $0.id == post.id } }
        put.answer(status: 404, body: notFound)
        await until("the old session recovered the text") { session.draft == "hi" && session.postTask == nil }
        try await ownerActs()
        XCTAssertNil(successor.postTask, "the start posted before its round ended")
        try await answerMessages("A")
        try await answerMode("A")
        await settle(connecting, "the connect ended")
        return successor
    }

    /// The next start over the same journal (the next launch or reconnect)
    /// loads the entry, posts it, and on the 404 brings its text back to
    /// the composer, unless the entry left the journal.
    private func assertNextStartBringsNothingBack(
        after successor: ChatSession, store: ChatCacheStore, entry post: PendingChatSend
    ) async throws {
        let later = makeSuccessor(of: successor, store: store)
        await later.loadPendingPosts()
        XCTAssertFalse(later.posts.contains { $0.id == post.id }, "the next start loads the cleared entry")
        later.engineHasQueue = true
        later.setForegroundActive(true)
        later.flushPendingPosts()
        if later.postTask != nil {
            try await held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
                .answer(status: 404, body: notFound)
            await until("the next start handled its 404") { later.postTask == nil }
        }
        XCTAssertEqual(later.draft, "", "the next start brings the cleared text back")
    }
}
