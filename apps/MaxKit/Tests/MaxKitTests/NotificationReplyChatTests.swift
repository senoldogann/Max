import Foundation
import XCTest
@testable import MaxKit

/// A reply typed on a notification that is still queued shows in its chat
/// (task 461). Review of PR 552, finding 3: the queued answer was
/// invisible, so an owner who opened the chat offline typed it again,
/// under a new id, and the agent acted twice once the connection came back.
@MainActor
final class NotificationReplyChatTests: DeletedChatTestCase {

    private func replyQueue(of session: ChatSession) throws -> NotificationReplyQueue {
        try XCTUnwrap(session.notificationReplyQueue)
    }

    func testAQueuedReplyShowsAsWaitingToSendInItsChatOnly() async throws {
        let (session, store) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let queue = try replyQueue(of: session)
        let reply = QueuedNotificationReply(conversationID: "A", text: "yes, send it")
        try queue.enqueue(reply)
        try queue.enqueue(QueuedNotificationReply(conversationID: "B", text: "for another chat"))

        session.showNotificationReplies()

        let bubble = try XCTUnwrap(session.transcript.messages.first { $0.id == reply.messageID })
        XCTAssertEqual(bubble.role, .owner)
        XCTAssertEqual(bubble.text, "yes, send it")
        XCTAssertEqual(
            queuedCaption(runState: bubble.runState, runID: bubble.runID, isOffline: session.isReadOnly),
            .waitingToSend
        )
        XCTAssertFalse(session.transcript.messages.contains { $0.text == "for another chat" })
        // The queued words are not stored history: the cache never keeps them.
        session.writeCache()
        try await assertCache(store, holds: "A", texts: ["from A"], after: session)
    }

    func testAReplyThatLeftTheQueueWithoutARunLeavesTheChat() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let queue = try replyQueue(of: session)
        let reply = QueuedNotificationReply(conversationID: "A", text: "yes")
        try queue.enqueue(reply)
        session.showNotificationReplies()
        XCTAssertTrue(session.transcript.messages.contains { $0.id == reply.messageID })

        queue.remove(messageID: reply.messageID)
        session.showNotificationReplies()

        XCTAssertFalse(session.transcript.messages.contains { $0.id == reply.messageID })
        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A"])
    }

    /// A delivered reply stays on screen until the next load brings its
    /// stored copy, which has the same id: it never blinks out.
    func testADeliveredReplyStaysUntilTheStoredCopyReplacesIt() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let queue = try replyQueue(of: session)
        let reply = QueuedNotificationReply(conversationID: "A", text: "yes")
        try queue.enqueue(reply)
        session.showNotificationReplies()

        queue.remove(messageID: reply.messageID)
        session.showNotificationReplies(delivered: [reply.messageID])
        session.showNotificationReplies()

        XCTAssertTrue(session.transcript.messages.contains { $0.id == reply.messageID })
    }

    /// Task 930: failed bubble stays; retry once, dismiss drops.
    func testAFailedReplyStaysRecoverableUntilRetryOrDismiss() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let queue = try replyQueue(of: session)
        let failed = QueuedNotificationReply(conversationID: "A", text: "keep me", failedAt: Date())
        let other = QueuedNotificationReply(conversationID: "A", text: "drop me", failedAt: Date())
        try queue.enqueue(failed); try queue.enqueue(other)
        session.notificationReplyNotices = RecordedReplyNotices()
        var sent: [UUID] = []
        session.notificationReplySend = { sent.append($0.messageID) }
        session.showNotificationReplies()
        let bubble = try XCTUnwrap(session.transcript.messages.first { $0.id == failed.messageID })
        XCTAssertEqual(bubble.text, "keep me")
        XCTAssertTrue(bubble.notificationReplyFailed)
        XCTAssertNotNil(bubble.failure)
        await session.retryNotificationReply(failed.messageID)
        await session.retryNotificationReply(failed.messageID)
        XCTAssertEqual(sent, [failed.messageID])
        XCTAssertEqual(queue.failed().map(\.messageID), [other.messageID])
        session.dismissNotificationReply(other.messageID)
        XCTAssertEqual(queue.failed(), [])
        XCTAssertFalse(session.transcript.messages.contains { $0.id == other.messageID })
    }

    /// Task 936: origin A is not retried through client B, a double
    /// tap claims once, and a failed reply for a gone chat (terminal
    /// 404) stays reachable for copy/dismiss outside its conversation.
    func testRetryKeepsOriginAndOrphanedFailedStaysReachable() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")
        await loseConnection(session)
        let queue = try replyQueue(of: session)
        let mine = QueuedNotificationReply(conversationID: "A", text: "mine",
            localOrigin: "origin-a", failedAt: Date())
        let orphan = QueuedNotificationReply(conversationID: "gone", text: "orphan", failedAt: Date())
        try queue.enqueue(mine); try queue.enqueue(orphan)
        session.notificationReplyNotices = RecordedReplyNotices()
        var sent: [UUID] = []
        session.notificationReplySend = { sent.append($0.messageID) }
        session.notificationReplyOrigin = { "origin-b" }; session.showNotificationReplies()
        XCTAssertEqual(session.orphanedFailedReplies.map(\.messageID), [orphan.messageID])
        await session.retryNotificationReply(mine.messageID)
        XCTAssertEqual(sent, []); XCTAssertEqual(queue.failed().count, 2)
        session.notificationReplyOrigin = { "origin-a" }
        async let first: Void = session.retryNotificationReply(mine.messageID)
        async let second: Void = session.retryNotificationReply(mine.messageID)
        _ = await (first, second); XCTAssertEqual(sent, [mine.messageID])
        session.dismissNotificationReply(orphan.messageID)
        XCTAssertEqual(session.orphanedFailedReplies, []); XCTAssertEqual(queue.failed(), [])
    }

    /// A chat opened later, as after a cold launch, shows what still waits.
    func testOpeningTheChatShowsItsQueuedReply() async throws {
        let (session, _) = try makeSession()
        let queue = try replyQueue(of: session)
        let reply = QueuedNotificationReply(conversationID: "A", text: "later")
        try queue.enqueue(reply)

        try await open(session, "A")

        XCTAssertEqual(session.transcript.messages.map(\.text), ["from A", "later"])
    }
}
