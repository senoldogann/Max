import Foundation
import XCTest
@testable import MaxKit

/// Leftovers from the reviews of the deleted-chat PR (task 363, landed as
/// #325), task 379: the chat a replaced session had open is opened again
/// instead of the newest one (item 1), a send discarded after it created
/// its chat leaves that chat to the carried draft instead of an empty one
/// (item 2), and a drawer delete that never got an answer keeps the
/// own-delete mark (item 3).
@MainActor
final class CarriedChatTests: DeletedChatTestCase {

    /// The owner is reading B while A is the newest chat. The reconnect
    /// replaces the session, and the new one opens B, the chat on screen,
    /// instead of moving the owner to A.
    func testTheReplacementOpensTheChatTheOwnerWasReading() async throws {
        let (session, store) = try makeSession()
        try await open(session, "B")

        let successor = try await replaceAsIOS(session, store: store) { _ in
            try await self.held("GET /v1/version").answer(self.versionJSON)
            try await self.answerMessages("B")
            try await self.answerMode("B")
        }

        XCTAssertEqual(successor.openConversationID, "B", "the owner moved off the chat on screen")
        XCTAssertFalse(
            requests.hasArrived("GET /v1/conversations"), "the chat list was loaded"
        )
        XCTAssertFalse(
            requests.hasArrived("GET /v1/conversations/A/messages"), "the newest chat was loaded"
        )
    }

    /// The chat the old session had open is gone by the time the
    /// replacement starts: the deleted-chat path of #325 runs, with its
    /// notice and the newest remaining chat.
    func testTheReplacementLeavesAChatThatIsGone() async throws {
        let (session, store) = try makeSession()
        try await open(session, "B")

        let successor = try await replaceAsIOS(session, store: store) { _ in
            try await self.held("GET /v1/version").answer(self.versionJSON)
            try await self.held("GET /v1/conversations/B/messages")
                .answer(status: 404, body: self.notFound)
            try await self.held("GET /v1/conversations")
                .answer("[\(HeldEngine.conversationJSON("A"))]")
            try await self.answerMode("A")
            try await self.answerMessages("A")
        }

        XCTAssertEqual(successor.notice, .chatDeletedElsewhere)
        XCTAssertEqual(successor.openConversationID, "A")
    }

    /// A send is discarded after `ensureConversationID` created its chat.
    /// The chat is handed over, and the replacement puts the carried draft
    /// into it instead of leaving an empty chat on maxd and a draft with no
    /// chat behind it.
    func testASendDiscardedAfterTheChatWasCreatedKeepsThatChat() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        session.startNewConversation()
        session.setDraft("hi")
        let sending = Task { await session.send(spoken: false, language: "en") }
        let created = try await held("POST /v1/conversations")
        session.stopWatching()
        created.answer(HeldEngine.conversationJSON("N"))
        await settle(sending, "the discarded send ended")

        XCTAssertEqual(session.openConversationID, "N", "the created chat was not kept")

        let successor = try await replaceAsIOS(session, store: store) { _ in
            try await self.held("GET /v1/version").answer(self.versionJSON)
            try await self.held("GET /v1/conversations/N/messages").answer("[]")
            try await self.answerMode("N")
        }

        XCTAssertEqual(successor.openConversationID, "N")
        XCTAssertEqual(successor.draft, "hi")
        XCTAssertFalse(
            requests.hasArrived("GET /v1/conversations"), "the chat list was loaded"
        )
    }

    /// A drawer delete that never got an answer keeps the own-delete mark:
    /// the 404 the same delete leaves later is this device's own, so its
    /// unsent text stays dropped and no notice blames another device.
    func testADeleteWithNoAnswerKeepsTheMarkAndDropsTheText() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        let journal = try await addUnsentMessages(["unsent"], to: session, in: "A")
        session.deletionStarted(id: "A")

        let left = await session.deletionEnded(id: "A", outcome: .unknown)

        XCTAssertFalse(left, "the chat left on an answer that never came")
        XCTAssertEqual(session.openConversationID, "A")
        await loseConnection(session)
        try await reconnectFindingAGoneListingNoChat(session)

        XCTAssertNil(session.notice)
        XCTAssertEqual(session.draft, "")
        XCTAssertTrue(try journal.load().isEmpty)
    }

    /// A delete maxd answered and kept drops the mark: a 404 for that chat
    /// later is another device's delete, with its notice.
    func testADeleteMaxdKeptLetsALaterNotFoundShowTheNotice() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        session.deletionStarted(id: "A")

        let left = await session.deletionEnded(id: "A", outcome: .kept)

        XCTAssertFalse(left)
        await loseConnection(session)
        try await reconnectFindingAGoneListingNoChat(session)

        XCTAssertEqual(session.notice, .chatDeletedElsewhere)
    }
}
