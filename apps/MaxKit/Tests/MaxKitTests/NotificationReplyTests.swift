import Foundation
import XCTest
@testable import MaxKit

/// The answer typed on a finished-run notification (task 461): which pushes
/// offer it, the queue that survives a restart, and the rule that a retry is
/// the same message id and never a second message.
final class NotificationReplyTests: XCTestCase {
    private var defaults: UserDefaults!
    private var suiteName: String!

    override func setUp() {
        super.setUp()
        suiteName = "NotificationReplyTests-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suiteName)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suiteName)
        defaults = nil
        suiteName = nil
        super.tearDown()
    }

    func testOnlyAFinishedRunOffersTheReplyAction() {
        XCTAssertTrue(canReplyFromNotification(kind: .runFinished(conversationID: "c1", runID: "r1")))
        XCTAssertTrue(canReplyFromNotification(kind: .runFinished(conversationID: "c1", runID: nil)))
        XCTAssertFalse(canReplyFromNotification(kind: .approval(id: "a1", summary: nil)))
        XCTAssertFalse(canReplyFromNotification(kind: .secretRequest(conversationID: "c1")))
        XCTAssertFalse(canReplyFromNotification(kind: .runBlocked(resetsAt: nil)))
        XCTAssertFalse(canReplyFromNotification(kind: .soulChanged))
        XCTAssertFalse(canReplyFromNotification(kind: nil))
    }

    func testTheQueueSurvivesARestart() {
        let queue = NotificationReplyQueue(defaults: defaults)
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "Yes, send it"))

        // A new store over the same defaults is the next process.
        let restarted = NotificationReplyQueue(defaults: defaults)
        XCTAssertEqual(restarted.pending().map(\.text), ["Yes, send it"])
        XCTAssertEqual(restarted.pending().map(\.conversationID), ["c1"])
    }

    func testEveryAnswerKeepsItsOwnMessageID() {
        let queue = NotificationReplyQueue(defaults: defaults)
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "One"))
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "Two"))

        let ids = queue.pending().map(\.messageID)
        XCTAssertEqual(ids.count, 2)
        XCTAssertNotEqual(ids[0], ids[1])
    }

    func testTheCapPushesTheOldestOut() {
        let queue = NotificationReplyQueue(defaults: defaults)
        for index in 0..<(NotificationReplyQueue.maxCount + 2) {
            queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "answer \(index)"))
        }
        let kept = queue.pending()
        XCTAssertEqual(kept.count, NotificationReplyQueue.maxCount)
        XCTAssertEqual(kept.first?.text, "answer 2")
        XCTAssertEqual(kept.last?.text, "answer \(NotificationReplyQueue.maxCount + 1)")
    }

    func testAnExpiredAnswerIsNotSent() async {
        let queue = NotificationReplyQueue(defaults: defaults)
        let old = Date().addingTimeInterval(-(NotificationReplyQueue.maxAge + 60))
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "old", queuedAt: old))
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "new"))

        var sent: [String] = []
        await queue.flush { reply in
            sent.append(reply.text)
            return .delivered
        }
        XCTAssertEqual(sent, ["new"])
        XCTAssertEqual(queue.pending().map(\.text), [])
    }

    func testFlushSendsEachAnswerOnceAndKeepsTheOneThatCouldNotReachMaxd() async {
        let queue = NotificationReplyQueue(defaults: defaults)
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "delivered"))
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "refused"))
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "offline"))

        var sent: [String] = []
        await queue.flush { reply in
            sent.append(reply.text)
            switch reply.text {
            case "delivered": return .delivered
            case "refused": return .refused
            default: return .retryLater
            }
        }
        XCTAssertEqual(sent, ["delivered", "refused", "offline"])
        XCTAssertEqual(queue.pending().map(\.text), ["offline"])
    }

    func testARetryKeepsTheSameMessageIDSoTheEngineSeesOneMessage() async {
        let queue = NotificationReplyQueue(defaults: defaults)
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "Yes"))

        var firstID: UUID?
        await queue.flush { reply in
            firstID = reply.messageID
            return .retryLater
        }
        var secondID: UUID?
        await queue.flush { reply in
            secondID = reply.messageID
            return .delivered
        }
        XCTAssertNotNil(firstID)
        XCTAssertEqual(firstID, secondID)
        XCTAssertEqual(queue.pending().count, 0)
    }

    func testUnreadableStoredAnswersAreClearedNotTrapped() {
        defaults.set(Data("not json".utf8), forKey: NotificationReplyQueue.defaultsKey)
        let queue = NotificationReplyQueue(defaults: defaults)
        XCTAssertEqual(queue.pending().count, 0)
        queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "after"))
        XCTAssertEqual(queue.pending().map(\.text), ["after"])
    }

    /// A reply is idempotent on its message id, so only an answer that says
    /// maxd refused it drops the owner's words.
    func testOnlyARefusalDropsTheAnswer() {
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.tailnetUnreachable), .retryLater
        )
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.http(statusCode: 502, body: "")),
            .retryLater
        )
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.http(statusCode: 426, body: "")),
            .retryLater
        )
        // maxd restarting: 503 while it stops, and any other 5xx.
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.http(statusCode: 503, body: "")),
            .retryLater
        )
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.http(statusCode: 500, body: "")),
            .retryLater
        )
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.updateNeeded(body: "")), .retryLater
        )
        // No client could be built (a Keychain that would not open): the
        // answer is kept, never dropped.
        XCTAssertEqual(notificationReplySendOutcome(for: NoClientError()), .retryLater)
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.http(statusCode: 409, body: "")),
            .refused
        )
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.http(statusCode: 404, body: "")),
            .refused
        )
        XCTAssertEqual(
            notificationReplySendOutcome(for: MaxClientError.invalidResponse), .refused
        )
    }
}

/// A failure that is not maxd answering, as when no client can be built.
private struct NoClientError: Error {}
