import Foundation
import XCTest
@testable import MaxKit

/// Recovered text and the replaced session's state across each root's own
/// order of calls. Found in review round 3 of PR 325 (task 363): a new-chat
/// start that failed handed over no new chat (item 1), both sessions of
/// the Mac's swap recovered the same entry, and so did the next session
/// after a mark that could not be saved (item 3), and the Mac's second
/// handover lost a drawer delete and a new chat (item 4). The Mac tests
/// here pause before `finish`, as the Mac does not
/// (`replaceWithAPauseBeforeFinish`): they check that the states this
/// reaches are still handled. The Mac's own order is in
/// `DeletedChatMacOrderTests`.
@MainActor
final class DeletedChatSwapTests: DeletedChatTestCase {

    /// A replacement on a new chat whose version check fails with the
    /// connection, then a second replacement: it never loads the chat
    /// list or another chat, and the text is in the composer once.
    func testANewChatStartThatFailsStillHandsANewChatOver() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        _ = try await addUnsentMessages(["queued"], to: session, in: "A")
        await loseConnection(session)
        try await reconnectFindingAGone(session)

        let offline = try await replaceAsIOS(session, store: store) { _ in
            try await self.held("GET /v1/version").fail(.cannotConnectToHost)
        }
        XCTAssertFalse(offline.isConnected, "the start reached maxd")
        // The offline session is in the foreground and polls the version too.
        answerEveryVersionCheck()
        let second = try await replaceAsIOS(offline, store: store) { _ in }
        XCTAssertTrue(second.isConnected, "the second start did not reach maxd")

        XCTAssertFalse(requests.hasArrived("GET /v1/conversations"), "the chat list was loaded")
        XCTAssertFalse(requests.hasArrived("GET /v1/conversations/A/messages"), "a chat was loaded")
        XCTAssertNil(second.openConversationID)
        XCTAssertEqual(second.draft, "queued")
    }

    /// The Mac's swap: the old session's post and the new session's post of
    /// the same entry both get the 404, the old one's first. The text is in
    /// the new chat's composer once.
    func testBothSessionsOfTheMacSwapSeeingTheSame404RecoverTheTextOnce() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        answerEveryVersionCheck()

        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { successor in
            // The Mac's start carries the chat on screen (task 379): A's
            // messages and A itself, never the list.
            try await self.answerCarriedChat("A")
            await self.until("the new session opened A") { successor.openConversationID == "A" }
            put.answer(status: 404, body: self.notFound)
            await self.until("the old session recovered the text") { session.draft == "hi" }
            successor.setForegroundActive(true)
            try await self.held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
                .answer(status: 404, body: self.notFound)
            await self.until("the new session left A") {
                successor.openConversationID == nil && successor.postTask == nil
            }
        }

        XCTAssertEqual(successor.draft, "hi")
        XCTAssertNil(successor.openConversationID)
        XCTAssertEqual(successor.notice, .chatDeletedElsewhereWithUnsentText)
        XCTAssertEqual(try XCTUnwrap(successor.pendingStore).load().map(\.isRecovered), [true])
    }

    /// The mark of a recovered entry could not be saved, so the journal
    /// still offers it for posting: the next session never posts it and
    /// never recovers it a second time.
    func testAnEntryWhoseRecoveredMarkWasNotSavedIsNeitherPostedNorRecoveredAgain() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        let journal = try XCTUnwrap(session.pendingStore)
        try lockJournal(journal)
        put.answer(status: 404, body: notFound)
        await until("the session recovered the text") { session.draft == "hi" && session.postTask == nil }
        try unlockJournal(journal)
        XCTAssertEqual(try journal.load().map(\.id), [post.id])
        XCTAssertEqual(try journal.load().map(\.isRecovered), [false])

        let successor = try await replaceAsIOS(session, store: store) { _ in
            try await self.held("GET /v1/version").answer(self.versionJSON)
        }
        successor.setForegroundActive(true)

        XCTAssertNil(successor.postTask, "the recovered entry was posted")
        XCTAssertEqual(successor.draft, "hi")
    }

    /// A delete the owner starts from the drawer while the Mac connects
    /// is still this device's own once the new session took over: its 404
    /// shows no notice.
    func testADrawerDeleteStartedDuringTheMacConnectStaysOwn() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")

        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { _ in
            // The start carries A, the chat on screen (task 379).
            try await self.answerStartOpeningCarried("A")
            session.deletionStarted(id: "A")
        }
        XCTAssertEqual(successor.openConversationID, "A")
        let reload = Task { await successor.open(conversationID: "A") }
        // The messages 404 can cancel the parallel approval-mode request
        // before it arrives, so the test never waits for it.
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
        await settle(reload, "the reload ended")

        XCTAssertNil(successor.notice)
        XCTAssertNil(successor.openConversationID)
    }

    /// The owner presses New chat while the Mac connects: the new session
    /// is on a new chat too, not on the chat its start opened.
    func testANewChatPressedDuringTheMacConnectCarriesOver() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")

        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { _ in
            // The start carries A (task 379); New chat during the connect
            // still wins over it.
            try await self.answerStartOpeningCarried("A")
            session.startNewConversation()
        }

        XCTAssertNil(successor.openConversationID)
        XCTAssertTrue(successor.transcript.messages.isEmpty)
    }

    /// Both sessions of the Mac's swap recover "hi", and the owner sends it
    /// with more text from the old session before the connect returns
    /// (review round 4, item 1): it never comes back to the new session's
    /// composer, no notice offers it, and it is not posted a second time.
    func testTextSentFromTheOldSessionDuringTheMacConnectDoesNotComeBack() async throws {
        let (session, store) = try makeSession()
        let successor = try await swapRecoveringOnBothSessions(session, store: store) {
            session.setDraft("more\n\nhi")
            let sending = Task { await session.send(spoken: false, language: "en") }
            try await self.held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
            await self.settle(sending, "the old session's send ended")
        }
        let journal = try XCTUnwrap(session.pendingStore)

        XCTAssertEqual(successor.draft, "")
        XCTAssertNil(successor.notice)
        XCTAssertEqual(try journal.load().map(\.text), ["more\n\nhi"])
        XCTAssertEqual(try journal.load().map(\.conversationID), ["N"])
        XCTAssertNil(successor.postTask, "the sent text was posted again")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds an entry to post")
        let sent = try XCTUnwrap(journal.load().first)
        try await assertPostedOnce(sent, from: session)
    }

    /// The same swap, but the owner empties the old session's composer
    /// instead (review round 4, item 1): the text stays gone, with no
    /// notice and nothing left in the journal.
    func testTextClearedOnTheOldSessionDuringTheMacConnectDoesNotComeBack() async throws {
        let (session, store) = try makeSession()
        let successor = try await swapRecoveringOnBothSessions(session, store: store) {
            session.setDraft("")
        }
        let journal = try XCTUnwrap(session.pendingStore)

        XCTAssertEqual(successor.draft, "")
        XCTAssertNil(successor.notice)
        XCTAssertTrue(try journal.load().isEmpty)
        XCTAssertNil(successor.postTask, "the cleared text was posted")
    }

    /// The owner empties the old session's composer during the Mac's
    /// connect while the new session's own post of "hi" is still unanswered;
    /// that post gets its 404 only after `finish` (review round 5, item 1):
    /// the text stays gone, with no notice of either kind and nothing in
    /// the journal.
    func testTextClearedOnTheOldSessionStaysGoneWhenTheNewPostFailsAfterTheSwap() async throws {
        let (session, store) = try makeSession()
        let (successor, newPut) = try await swapWithTheNewPostInFlight(session, store: store) {
            session.setDraft("")
        }
        let journal = try XCTUnwrap(session.pendingStore)

        newPut.answer(status: 404, body: notFound)
        await until("the new session handled its 404") { successor.postTask == nil }

        XCTAssertEqual(successor.draft, "", "the cleared text came back")
        XCTAssertNil(successor.notice, "a notice offers the cleared text")
        XCTAssertTrue(try journal.load().isEmpty, "the cleared entry is back in the journal")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds the cleared entry")
    }

    /// The same, but the new session's post fails with a 500 instead of
    /// the 404 (review round 6, finding 1): the entry that left the queue
    /// is neither saved for review nor offered in the composer again.
    func testTextClearedOnTheOldSessionStaysGoneWhenTheNewPostGetsA500() async throws {
        try await clearWithTheNewPostInFlight { $0.answer(status: 500, body: #"{"detail":"engine error"}"#) }
    }

    /// The same, with the connection lost instead of the 500.
    func testTextClearedOnTheOldSessionStaysGoneWhenTheNewPostLosesTheConnection() async throws {
        try await clearWithTheNewPostInFlight { $0.fail(.cannotConnectToHost) }
    }

    /// The same, but maxd accepts the new session's post: the success only
    /// removes a journal file already gone.
    func testTextClearedOnTheOldSessionStaysGoneWhenTheNewPostSucceeds() async throws {
        let (session, store) = try makeSession()
        let (successor, newPut) = try await swapWithTheNewPostInFlight(session, store: store) {
            session.setDraft("")
        }
        let journal = try XCTUnwrap(session.pendingStore)

        newPut.answer(status: 201, body: #"{"run_id":"run-1","run_state":"running"}"#)
        await until("the new session's post ended") { successor.postTask == nil }

        XCTAssertTrue(try journal.load().isEmpty)
        XCTAssertTrue(successor.posts.isEmpty)
        XCTAssertEqual(successor.draft, "")
        XCTAssertNil(successor.notice)
    }

    /// The same, but the owner sends "hi" from the old session instead
    /// (review round 5, item 1): after the new post's late 404 the text is
    /// not offered again, the journal holds only the sent message, and
    /// maxd received that message once. The new session was still on A,
    /// so it leaves A with the plain notice, which offers no text.
    func testTextSentFromTheOldSessionStaysSentWhenTheNewPostFailsAfterTheSwap() async throws {
        let (session, store) = try makeSession()
        let (successor, newPut) = try await swapWithTheNewPostInFlight(session, store: store) {
            let sending = Task { await session.send(spoken: false, language: "en") }
            try await self.held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
            await self.settle(sending, "the old session's send ended")
        }
        let journal = try XCTUnwrap(session.pendingStore)

        newPut.answer(status: 404, body: notFound)
        try await held("GET /v1/conversations").answer("[]")
        await until("the new session handled its 404") { successor.postTask == nil }

        XCTAssertEqual(successor.draft, "", "the sent text came back")
        XCTAssertEqual(successor.notice, .chatDeletedElsewhere, "a notice offers the sent text")
        XCTAssertNil(successor.openConversationID)
        XCTAssertEqual(try journal.load().map(\.conversationID), ["N"], "the sent entry is back in the journal")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds an entry to post")
        let sent = try XCTUnwrap(journal.load().first)
        XCTAssertEqual(sent.text, "hi")
        try await assertPostedOnce(sent, from: session)
    }

    /// The old session could not save the recovered mark of "hi", so the
    /// new session loads it unmarked; the owner empties the old composer
    /// during the Mac's connect (review round 5, item 2): the new session
    /// never posts the entry, and the text stays gone.
    func testAnUnmarkedEntryClearedDuringTheMacConnectIsNotPosted() async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        let journal = try XCTUnwrap(session.pendingStore)
        try lockJournal(journal)
        put.answer(status: 404, body: notFound)
        await until("the session recovered the text") { session.draft == "hi" && session.postTask == nil }
        try unlockJournal(journal)
        XCTAssertEqual(try journal.load().map(\.isRecovered), [false])
        answerEveryVersionCheck()

        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { successor in
            await self.until("the start read the journal") { successor.posts.contains { $0.id == post.id } }
            session.dismissNotice()
            session.setDraft("")
        }
        successor.setForegroundActive(true)

        XCTAssertNil(successor.postTask, "the cleared entry was posted")
        XCTAssertFalse(successor.posts.contains { $0.id == post.id }, "the new session holds the cleared entry")
        XCTAssertTrue(try journal.load().isEmpty)
        XCTAssertEqual(successor.draft, "")
        XCTAssertNil(successor.notice)
    }

    /// The new session's post of "hi" fails with a 500 before `finish`, so
    /// `postFailed` puts the text in the new composer and sets `retryPost`
    /// to the entry; meanwhile the owner sends the text from the old
    /// session, so `finish` takes the entry out of the queue (review round
    /// 8, item 2). The composer must lose the text with it: sending it
    /// there would post the entry into A again, under the same ID.
    func testTextOfAFailedPostThatTheOldSessionSentLeavesTheComposer() async throws {
        try await failedPostWithTheOldSessionActing { session in
            let sending = Task { await session.send(spoken: false, language: "en") }
            try await self.held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
            await self.settle(sending, "the old session's send ended")
        }
    }

    /// The same, where the owner empties the old composer instead: the
    /// failed entry's text leaves the new composer with the entry.
    func testTextOfAFailedPostThatTheOldSessionClearedLeavesTheComposer() async throws {
        try await failedPostWithTheOldSessionActing { session in
            session.setDraft("")
        }
    }

    /// The Mac's swap where the new session's post of "hi" gets a 500 while
    /// the old session later gets its 404 and recovers the text, which
    /// `ownerActs` then sends or clears on the old session, all before the
    /// second handover.
    private func failedPostWithTheOldSessionActing(
        _ ownerActs: @escaping (ChatSession) async throws -> Void
    ) async throws {
        let (session, store) = try makeSession()
        let (post, put) = try await sendHeld("hi", from: session)
        let journal = try XCTUnwrap(session.pendingStore)
        answerEveryVersionCheck()
        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { successor in
            // The Mac's start carries A (task 379): its messages and the
            // chat itself, not the list.
            try await self.answerCarriedChat("A")
            await self.until("the new session opened A") { successor.openConversationID == "A" }
            let newPut = try await self.held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            put.answer(status: 404, body: self.notFound)
            await self.until("the old session recovered the text") {
                session.draft == "hi" && session.postTask == nil
            }
            newPut.answer(status: 500, body: #"{"detail":"engine error"}"#)
            await self.until("the new session offered its text") {
                successor.draft == "hi" && successor.postTask == nil
            }
            XCTAssertEqual(successor.retryPost?.id, post.id, "before the second handover")
            try await ownerActs(session)
        }
        let putKey = "PUT /v1/conversations/A/messages/\(post.id.uuidString)"

        XCTAssertEqual(successor.draft, "", "the failed entry's text stays in the composer")
        XCTAssertNil(successor.retryPost, "the failed entry waits to be sent again")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds the acknowledged entry")
        XCTAssertFalse(
            try journal.load().contains { $0.id == post.id },
            "the acknowledged entry is back in the journal"
        )
        XCTAssertFalse(
            successor.transcript.messages.contains { $0.id == post.id },
            "the failed entry's bubble stays on A"
        )
        // Nothing here sends the entry into A a second time.
        successor.setForegroundActive(true)
        successor.flushPendingPosts()
        XCTAssertNil(successor.postTask, "the new session posts the acknowledged entry")
        XCTAssertFalse(requests.hasArrived(putKey), "the entry was posted into A again")
    }

    /// The Mac's swap where the old session's post of "hi" and then the new
    /// session's post of it both get the 404; the old session's notice is
    /// dismissed, then `ownerActs` runs on it before the connect returns.
    private func swapRecoveringOnBothSessions(
        _ session: ChatSession, store: ChatCacheStore, ownerActs: @escaping () async throws -> Void
    ) async throws -> ChatSession {
        let (post, put) = try await sendHeld("hi", from: session)
        answerEveryVersionCheck()
        return try await replaceWithAPauseBeforeFinish(session, store: store) { successor in
            // The Mac's start carries A (task 379): its messages and the
            // chat itself, not the list.
            try await self.answerCarriedChat("A")
            await self.until("the new session opened A") { successor.openConversationID == "A" }
            put.answer(status: 404, body: self.notFound)
            await self.until("the old session recovered the text") { session.draft == "hi" }
            try await self.held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
                .answer(status: 404, body: self.notFound)
            await self.until("the new session recovered the text") {
                successor.draft == "hi" && successor.postTask == nil
            }
            session.dismissNotice()
            try await ownerActs()
        }
    }

    /// The Mac's swap where the old session's post of "hi" gets the 404 and
    /// recovers it while the new session's post of it is still unanswered;
    /// the old session's notice is dismissed, then `ownerActs` runs on it
    /// before the connect returns. Returns the new session and its post.
    private func swapWithTheNewPostInFlight(
        _ session: ChatSession, store: ChatCacheStore, ownerActs: @escaping () async throws -> Void
    ) async throws -> (ChatSession, HeldRequest) {
        let (post, put) = try await sendHeld("hi", from: session)
        answerEveryVersionCheck()
        var newPut: HeldRequest?
        let successor = try await replaceWithAPauseBeforeFinish(session, store: store) { successor in
            // The Mac's start carries A (task 379): its messages and the
            // chat itself, not the list.
            try await self.answerCarriedChat("A")
            await self.until("the new session opened A") { successor.openConversationID == "A" }
            put.answer(status: 404, body: self.notFound)
            await self.until("the old session recovered the text") { session.draft == "hi" }
            newPut = try await self.held("PUT /v1/conversations/A/messages/\(post.id.uuidString)")
            session.dismissNotice()
            try await ownerActs()
        }
        let journal = try XCTUnwrap(session.pendingStore)
        XCTAssertEqual(successor.draft, "", "before the new session's 404")
        XCTAssertEqual(try journal.load().map(\.id).contains(post.id), false, "before the new session's 404")
        return (successor, try XCTUnwrap(newPut))
    }

    /// The owner empties the old composer while the new session's post of
    /// "hi" is unanswered, and `fail` ends that post another way than a 404.
    private func clearWithTheNewPostInFlight(fail: (HeldRequest) -> Void) async throws {
        let (session, store) = try makeSession()
        let (successor, newPut) = try await swapWithTheNewPostInFlight(session, store: store) {
            session.setDraft("")
        }
        let journal = try XCTUnwrap(session.pendingStore)

        fail(newPut)
        await until("the new session handled the failure") { successor.postTask == nil }

        XCTAssertTrue(try journal.load().isEmpty, "the cleared entry was saved for review")
        XCTAssertEqual(successor.draft, "", "the cleared text came back")
        XCTAssertNil(successor.retryPost, "the cleared entry waits for review")
        XCTAssertTrue(successor.posts.isEmpty, "the new session holds the cleared entry")
    }

    /// maxd received this entry's post once, from the old session that
    /// sent it, and no second post of it is waiting.
    private func assertPostedOnce(_ entry: PendingChatSend, from session: ChatSession) async throws {
        let key = "PUT /v1/conversations/\(entry.conversationID)/messages/\(entry.id.uuidString)"
        _ = try await held(key)
        XCTAssertNotNil(session.postTask, "the post maxd received is not the old session's")
        XCTAssertFalse(requests.hasArrived(key), "the sent message was posted twice")
    }

    // MARK: - Helpers

    /// Makes the journal's folder read-only, so no entry can be saved.
    private func lockJournal(_ journal: PendingChatStore) throws {
        try setPermissions(0o500, of: journal)
        addTeardownBlock { try setPermissions(0o700, of: journal) }
    }

    private func unlockJournal(_ journal: PendingChatStore) throws {
        try setPermissions(0o700, of: journal)
    }
}

private func setPermissions(_ permissions: Int, of journal: PendingChatStore) throws {
    try FileManager.default.setAttributes([.posixPermissions: permissions], ofItemAtPath: journal.directory.path)
}
