import Foundation
import XCTest
@testable import MaxKit

/// Recovered text and the replaced session's state across each root's own
/// order of calls. Found in review round 3 of PR 325 (task 363): a new-chat
/// start that failed handed over no new chat (item 1), both sessions of
/// the Mac's swap recovered the same entry, and so did the next session
/// after a mark that could not be saved (item 3), and the Mac's second
/// handover lost a drawer delete and a new chat (item 4).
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

        let successor = try await replaceAsMac(session, store: store) { successor in
            try await self.held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("A"))]")
            try await self.answerMessages("A")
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

        let successor = try await replaceAsMac(session, store: store) { _ in
            try await self.answerStartOpeningA()
            session.deletionStarted(id: "A")
        }
        XCTAssertEqual(successor.openConversationID, "A")
        let reload = Task { await successor.open(conversationID: "A") }
        try await held("GET /v1/conversations/A/messages").answer(status: 404, body: notFound)
        try await held("GET /v1/conversations/A").answer(status: 404, body: notFound)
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

        let successor = try await replaceAsMac(session, store: store) { _ in
            try await self.answerStartOpeningA()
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

    /// The Mac's swap where the old session's post of "hi" and then the new
    /// session's post of it both get the 404; the old session's notice is
    /// dismissed, then `ownerActs` runs on it before the connect returns.
    private func swapRecoveringOnBothSessions(
        _ session: ChatSession, store: ChatCacheStore, ownerActs: @escaping () async throws -> Void
    ) async throws -> ChatSession {
        let (post, put) = try await sendHeld("hi", from: session)
        answerEveryVersionCheck()
        return try await replaceAsMac(session, store: store) { successor in
            try await self.held("GET /v1/conversations").answer("[\(HeldEngine.conversationJSON("A"))]")
            try await self.answerMessages("A")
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
