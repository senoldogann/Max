import Foundation
import XCTest
@testable import MaxKit

/// The answer typed on a finished-run notification (task 461): which pushes
/// offer it, the files that keep it across a restart, the sender both apps
/// use, and the rule that a retry is the same message id and never a second
/// message.
@MainActor
final class NotificationReplyTests: XCTestCase {
    private var directory: URL!
    private var queue: NotificationReplyQueue!
    private var notices: RecordedReplyNotices!
    private var sender: NotificationReplySender!

    override func setUp() {
        super.setUp()
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("NotificationReplyTests-\(UUID().uuidString)", isDirectory: true)
        queue = NotificationReplyQueue(store: NotificationReplyStore(directory: directory))
        notices = RecordedReplyNotices()
        sender = NotificationReplySender(notices: notices)
    }

    override func tearDown() {
        try? FileManager.default.removeItem(at: directory)
        super.tearDown()
    }

    func testOnlyAFinishedRunOffersTheReplyAction() {
        XCTAssertTrue(canReplyFromNotification(kind: .runFinished(conversationID: "c1", runID: "r1")))
        XCTAssertFalse(canReplyFromNotification(kind: .approval(id: "a1", summary: nil, titleKey: nil)))
        XCTAssertFalse(canReplyFromNotification(kind: .notificationReplyFailed(conversationID: "c1")))
        XCTAssertFalse(canReplyFromNotification(kind: nil))
    }

    // MARK: - The files

    func testTheQueueSurvivesARestart() throws {
        try queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "Yes, send it"))

        // A new store over the same folder is the next process.
        let restarted = NotificationReplyQueue(store: NotificationReplyStore(directory: directory))
        XCTAssertEqual(restarted.pending().map(\.text), ["Yes, send it"])
        XCTAssertEqual(restarted.pending().map(\.conversationID), ["c1"])
    }

    /// Review of PR 552, finding 6: the text sat in UserDefaults, which
    /// goes into backups. It is now one private file per answer, kept out
    /// of backups like the pending-message journal.
    func testEachAnswerIsAPrivateFileKeptOutOfBackups() throws {
        let reply = QueuedNotificationReply(conversationID: "c1", text: "door code 4821")
        try queue.enqueue(reply)

        let file = queue.store.url(for: reply.messageID)
        let attributes = try FileManager.default.attributesOfItem(atPath: file.path)
        XCTAssertEqual((attributes[.posixPermissions] as? NSNumber)?.intValue, 0o600)
        let folder = try FileManager.default.attributesOfItem(atPath: directory.path)
        XCTAssertEqual((folder[.posixPermissions] as? NSNumber)?.intValue, 0o700)
        XCTAssertEqual(try file.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)
    }

    /// One unreadable file drops only itself: the old single UserDefaults
    /// value lost every queued answer to one bad entry.
    func testAnUnreadableFileDropsOnlyItself() throws {
        try queue.enqueue(QueuedNotificationReply(conversationID: "c1", text: "kept"))
        try Data("not json".utf8).write(to: queue.store.url(for: UUID()))

        XCTAssertEqual(queue.pending().map(\.text), ["kept"])
        let files = try FileManager.default.contentsOfDirectory(atPath: directory.path)
        XCTAssertEqual(files.count, 1)
    }

    func testTheCapPushesTheOldestOut() throws {
        let start = Date()
        var dropped: [QueuedNotificationReply] = []
        for index in 0..<(NotificationReplyQueue.maxCount + 2) {
            dropped += try queue.enqueue(QueuedNotificationReply(
                conversationID: "c1", text: "answer \(index)", queuedAt: start.addingTimeInterval(Double(index))
            ))
        }
        let kept = queue.pending(now: start)
        XCTAssertEqual(kept.count, NotificationReplyQueue.maxCount)
        XCTAssertEqual(kept.first?.text, "answer 2")
        XCTAssertEqual(kept.last?.text, "answer \(NotificationReplyQueue.maxCount + 1)")
        XCTAssertEqual(dropped.map(\.text), ["answer 0", "answer 1"])
    }

    /// Review of PR 552, finding 3: an answer waited a week. It now lives
    /// a day, and one dated far ahead (a clock set back) expires too.
    func testAnAnswerLivesOneDay() {
        let now = Date()
        XCTAssertEqual(NotificationReplyQueue.lifetime, 24 * 60 * 60)
        let fresh = QueuedNotificationReply(conversationID: "c1", text: "a", queuedAt: now.addingTimeInterval(-3600))
        let stale = QueuedNotificationReply(
            conversationID: "c1", text: "b", queuedAt: now.addingTimeInterval(-NotificationReplyQueue.lifetime - 1)
        )
        let ahead = QueuedNotificationReply(
            conversationID: "c1", text: "c", queuedAt: now.addingTimeInterval(NotificationReplyQueue.lifetime + 1)
        )
        XCTAssertFalse(NotificationReplyQueue.isExpired(fresh, now: now))
        XCTAssertTrue(NotificationReplyQueue.isExpired(stale, now: now))
        XCTAssertTrue(NotificationReplyQueue.isExpired(ahead, now: now))
    }

    // MARK: - The sender

    /// Task 788: the reply keeps the row it came from even after disk reload.
    func testMacDrainOnlySendsRepliesAffixedToItsOrigin() async throws {
        for origin in ["current", "other", nil] {
            try queue.enqueue(QueuedNotificationReply(conversationID: "c", text: "reply", localOrigin: origin))
        }
        let sends = SendRecorder()
        await sender.drain(queue: queue, localOrigin: "current") { sends.ids.append($0.messageID) }
        XCTAssertEqual(sends.ids.count, 1)
        XCTAssertEqual(Set(queue.pending().map(\.localOrigin)), ["other", nil])
        XCTAssertEqual(notices.posted.map(\.reason), [.needsReview, .needsReview])
        await sender.drain(queue: queue, localOrigin: "current") { sends.ids.append($0.messageID) }
        XCTAssertEqual(sends.ids.count, 1)
        XCTAssertEqual(notices.posted.count, 2)
    }


    /// The id is made once, when the owner types, and stored before the
    /// first send: the retry from the queue sends the same id, so the
    /// engine replays one message instead of making a second.
    func testTheIDIsMadeOnceAndReusedOnRetry() async throws {
        let sends = SendRecorder()
        let replied = await sender.reply(conversationID: "c1", text: "  Yes, send it  ", queue: queue) {
            sends.ids.append($0.messageID)
            throw URLError(.notConnectedToInternet)
        }
        let entry = try XCTUnwrap(replied)
        XCTAssertEqual(entry.text, "Yes, send it")
        XCTAssertEqual(queue.pending().map(\.messageID), [entry.messageID])
        XCTAssertEqual(notices.posted, [.init(reason: .waiting, reply: entry)])

        await sender.drain(queue: queue) { sends.ids.append($0.messageID) }

        XCTAssertEqual(sends.ids, [entry.messageID, entry.messageID])
        XCTAssertEqual(queue.pending(), [])
        XCTAssertEqual(notices.removed, [entry.messageID])
    }

    /// The entry is on disk before the send starts, so a process killed
    /// mid-send keeps the words.
    func testTheAnswerIsStoredBeforeTheSend() async {
        let sends = SendRecorder()
        let queue = self.queue!
        await sender.reply(conversationID: "c1", text: "hello", queue: queue) { _ in
            sends.texts = queue.pending().map(\.text)
        }
        XCTAssertEqual(sends.texts, ["hello"])
        XCTAssertEqual(queue.pending(), [])
        XCTAssertEqual(notices.posted, [])
    }

    /// Review of PR 552, finding 3: a reply to a chat deleted meanwhile
    /// got a 404 and vanished with a log line. It now leaves the queue with
    /// a not-sent notice that quotes it and opens the chat.
    func testA404PostsANotSentNotice() async throws {
        let replied = await sender.reply(conversationID: "gone", text: "yes", queue: queue) { _ in
            throw MaxClientError.http(statusCode: 404, body: #"{"detail":"conversation not found"}"#)
        }
        let entry = try XCTUnwrap(replied)
        XCTAssertEqual(queue.pending(), [])
        XCTAssertEqual(notices.posted, [.init(reason: .notSent, reply: entry)])
        let notice = try XCTUnwrap(notices.posted.first)
        XCTAssertTrue(notice.body(locale: Locale(identifier: "en")).contains("yes"))
        XCTAssertEqual(pushKind(userInfo: notice.userInfo), .notificationReplyFailed(conversationID: "gone"))
        XCTAssertEqual(
            pushDestination(for: .notificationReplyFailed(conversationID: "gone")), .conversation("gone", runID: nil)
        )
    }

    func testADrainRefusalAndAnExpiryPostNotices() async throws {
        let now = Date()
        let old = QueuedNotificationReply(
            conversationID: "c1", text: "old", queuedAt: now.addingTimeInterval(-NotificationReplyQueue.lifetime - 60)
        )
        let refused = QueuedNotificationReply(conversationID: "c1", text: "refused", queuedAt: now)
        let offline = QueuedNotificationReply(conversationID: "c1", text: "offline", queuedAt: now.addingTimeInterval(1))
        for entry in [old, refused, offline] { try queue.enqueue(entry) }

        let sends = SendRecorder()
        await sender.drain(queue: queue, now: now) { reply in
            sends.texts.append(reply.text)
            if reply.text == "refused" { throw MaxClientError.http(statusCode: 404, body: "") }
            throw MaxClientError.tailnetUnreachable
        }

        XCTAssertEqual(sends.texts, ["refused", "offline"])
        XCTAssertEqual(queue.pending(now: now).map(\.text), ["offline"])
        XCTAssertEqual(notices.posted, [.init(reason: .notSent, reply: old), .init(reason: .notSent, reply: refused)])
    }

    func testTheCapTellsTheOwnerAboutTheAnswerItPushedOut() async throws {
        let start = Date().addingTimeInterval(-60)
        for index in 0..<NotificationReplyQueue.maxCount {
            try queue.enqueue(QueuedNotificationReply(
                conversationID: "c1", text: "answer \(index)", queuedAt: start.addingTimeInterval(Double(index))
            ))
        }
        let oldest = try XCTUnwrap(queue.pending().first)
        await sender.reply(conversationID: "c1", text: "newest", queue: queue, send: nil)
        XCTAssertEqual(notices.posted.first, .init(reason: .notSent, reply: oldest))
        XCTAssertEqual(queue.pending().count, NotificationReplyQueue.maxCount)
    }

    func testWhitespaceAloneSendsNothing() async {
        let sends = SendRecorder()
        let entry = await sender.reply(conversationID: "c1", text: " \n ", queue: queue) { sends.texts.append($0.text) }
        XCTAssertNil(entry)
        XCTAssertEqual(sends.texts, [])
        XCTAssertEqual(queue.pending(), [])
    }

    /// With no pairing there is nowhere to send or keep the answer: the
    /// owner gets the words back in a notice at once.
    func testNoPairingPostsANotSentNotice() async throws {
        let replied = await sender.reply(conversationID: "c1", text: "hi", queue: nil, send: nil)
        let entry = try XCTUnwrap(replied)
        XCTAssertEqual(notices.posted, [.init(reason: .notSent, reply: entry)])
    }

    func testTheOpenChatHearsEveryChange() async throws {
        let changes = SendRecorder()
        sender.onChange = { delivered in changes.ids += delivered }
        let replied = await sender.reply(conversationID: "c1", text: "queued", queue: queue) { _ in
            throw URLError(.timedOut)
        }
        let entry = try XCTUnwrap(replied)
        XCTAssertEqual(changes.ids, [])
        await sender.drain(queue: queue) { _ in }
        // The drain names what it delivered, so the chat keeps it on screen.
        XCTAssertEqual(changes.ids, [entry.messageID])
    }

    /// A reply is idempotent on its message id, so only an answer that says
    /// maxd refused it drops the owner's words.
    func testOnlyARefusalDropsTheAnswer() {
        let kept: [Error] = [
            MaxClientError.tailnetUnreachable,
            MaxClientError.http(statusCode: 502, body: ""),
            MaxClientError.http(statusCode: 503, body: ""),
            MaxClientError.http(statusCode: 500, body: ""),
            MaxClientError.updateNeeded(body: ""),
            URLError(.notConnectedToInternet),
            URLError(.timedOut),
            NoClientError(),
        ]
        for error in kept {
            XCTAssertEqual(notificationReplySendOutcome(for: error), .retryLater, "\(error)")
        }
        let refused: [Error] = [
            MaxClientError.http(statusCode: 404, body: ""),
            MaxClientError.http(statusCode: 409, body: ""),
            MaxClientError.http(statusCode: 413, body: ""),
            MaxClientError.http(statusCode: 422, body: ""),
            MaxClientError.invalidResponse,
        ]
        for error in refused {
            XCTAssertEqual(notificationReplySendOutcome(for: error), .refused, "\(error)")
        }
    }
}

/// A failure that is not maxd answering, as when no client can be built.
private struct NoClientError: Error {}

/// Records the notices instead of posting them.
@MainActor
final class RecordedReplyNotices: NotificationReplyNoticePosting {
    var posted: [NotificationReplyNotice] = []
    var removed: [UUID] = []

    func post(_ notice: NotificationReplyNotice) async {
        posted.append(notice)
    }

    func remove(messageID: UUID) {
        removed.append(messageID)
    }
}

/// What the send closures saw, kept on the main actor where they run.
@MainActor
final class SendRecorder {
    var ids: [UUID] = []
    var texts: [String] = []
}
