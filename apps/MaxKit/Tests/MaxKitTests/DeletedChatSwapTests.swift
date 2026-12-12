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
        let second = try await replaceAsIOS(offline, store: store) { _ in
            try await self.held("GET /v1/version").answer(self.versionJSON)
        }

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
