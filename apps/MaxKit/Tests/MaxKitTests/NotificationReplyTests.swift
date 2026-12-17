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

    /// Task 754, audit of main d7a237a5 finding 2: a file that could not
    /// be read (a locked phone, a passing I/O error) was deleted like a
    /// corrupt one, losing the draft. It is now kept and read again once
    /// it can be.
    func testAFileThatCannotBeReadIsKeptNotDeleted() throws {
        let reply = QueuedNotificationReply(conversationID: "c1", text: "keep me")
        try queue.enqueue(reply)
        let file = queue.store.url(for: reply.messageID)
        try FileManager.default.setAttributes([.posixPermissions: 0o000], ofItemAtPath: file.path)
        defer {
            try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        }

        XCTAssertEqual(queue.pending(), [])
        XCTAssertTrue(FileManager.default.fileExists(atPath: file.path))

        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        XCTAssertEqual(queue.pending().map(\.messageID), [reply.messageID])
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

    /// Task 963, dot's review of #1140: the cap moved a waiting entry
    /// to failed while another process held its claim, so a send ending
    /// retryLater stranded it where no drain would retry it. The cap
    /// now skips a held entry, and it is retried after retryLater.
    func testTheCapSkipsAnEntryAnotherStoreHolds() async throws {
        let start = Date()
        let held = QueuedNotificationReply(
            conversationID: "c1", text: "held", queuedAt: start)
        try queue.enqueue(held)
        for index in 1..<NotificationReplyQueue.maxCount {
            try queue.enqueue(QueuedNotificationReply(
                conversationID: "c1", text: "answer \(index)",
                queuedAt: start.addingTimeInterval(Double(index))))
        }
        // A second store over the same folder is the other process.
        let other = NotificationReplyQueue(
            store: NotificationReplyStore(directory: directory))
        let claim = try XCTUnwrap(other.claimWaiting(held))

        let dropped = try queue.enqueue(QueuedNotificationReply(
            conversationID: "c1", text: "newest",
            queuedAt: start.addingTimeInterval(Double(NotificationReplyQueue.maxCount))))

        XCTAssertFalse(dropped.contains { $0.messageID == held.messageID })
        XCTAssertTrue(queue.pending(now: start).contains { $0.messageID == held.messageID })
        XCTAssertFalse(queue.failed().contains { $0.messageID == held.messageID })
        claim.release()

        // The held send ends retryLater; the next drain retries it.
        let sends = SendRecorder()
        await sender.drain(queue: queue, now: start) { reply in
            sends.ids.append(reply.messageID)
            if reply.messageID == held.messageID { throw MaxClientError.tailnetUnreachable }
        }
        XCTAssertTrue(queue.pending(now: start).contains { $0.messageID == held.messageID })
        await sender.drain(queue: queue, now: start) { sends.ids.append($0.messageID) }
        XCTAssertEqual(sends.ids.filter { $0 == held.messageID }.count, 2)
        XCTAssertFalse(queue.pending(now: start).contains { $0.messageID == held.messageID })
    }

    /// Task 963: expiry likewise leaves a held entry waiting and
    /// re-checks it on the next pass, once the holder lets go.
    func testExpirySkipsAnEntryAnotherStoreHolds() throws {
        let start = Date()
        let stale = QueuedNotificationReply(
            conversationID: "c1", text: "stale", queuedAt: start)
        try queue.enqueue(stale)
        let other = NotificationReplyQueue(
            store: NotificationReplyStore(directory: directory))
        let claim = try XCTUnwrap(other.claimWaiting(stale))
        let later = start.addingTimeInterval(NotificationReplyQueue.lifetime + 1)

        XCTAssertEqual(queue.expire(now: later), [])
        XCTAssertEqual(queue.failed(), [])

        claim.release()
        XCTAssertEqual(queue.expire(now: later).map(\.messageID), [stale.messageID])
        XCTAssertEqual(queue.failed().map(\.messageID), [stale.messageID])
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

    /// Task 754, audit of main d7a237a5 finding 2: the PUT was accepted
    /// but its answer did not decode, and the entry was dropped as
    /// refused — with its id, so writing the words again made a second
    /// message. The entry now stays and the replay reuses the same id.
    func testAnAcceptedReplyWhoseAnswerDoesNotDecodeKeepsItsID() async throws {
        let sends = SendRecorder()
        let replied = await sender.reply(conversationID: "c1", text: "Yes, send it", queue: queue) {
            sends.ids.append($0.messageID)
            throw MaxClientError.decodingFailed(detail: "bad body", codingPath: "", typeName: "")
        }
        let entry = try XCTUnwrap(replied)
        XCTAssertEqual(queue.pending().map(\.messageID), [entry.messageID])
        XCTAssertEqual(notices.posted, [.init(reason: .waiting, reply: entry)])

        await sender.drain(queue: queue) { sends.ids.append($0.messageID) }

        XCTAssertEqual(sends.ids, [entry.messageID, entry.messageID])
        XCTAssertEqual(queue.pending(), [])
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

    /// Task 899: formatting the failed-reply banner must not extend its excerpt.
    func testPreviewCannotBringLaterWordsIntoANotice() {
        let reply = "**Yes**" + String(repeating: " ", count: 113) + "outside"
        let entry = QueuedNotificationReply(conversationID: "c1", text: reply, queuedAt: Date())
        let notice = NotificationReplyNotice(reason: .notSent, reply: entry)
        let body = notice.body(locale: Locale(identifier: "en"))
        XCTAssertTrue(body.contains("Yes"))
        XCTAssertFalse(body.contains("**"))
        XCTAssertFalse(body.contains("outside"))
        XCTAssertEqual(notice.reply.text, reply)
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

    /// Task 754, audit of main d7a237a5 finding 2: a reply typed while a
    /// drain awaited maxd let the cap evict the entry being dispatched,
    /// telling the owner it was not sent while the drain sent it anyway
    /// (and losing it on a retryable failure). Dispatching entries are
    /// now protected from eviction; the queue rides over the cap until
    /// the drain lands them.
    func testAReplyTypedDuringADrainCannotEvictWhatIsDispatching() async throws {
        let start = Date().addingTimeInterval(-60)
        for index in 0..<NotificationReplyQueue.maxCount {
            try queue.enqueue(QueuedNotificationReply(
                conversationID: "c1", text: "answer \(index)", queuedAt: start.addingTimeInterval(Double(index))
            ))
        }
        let sends = SendRecorder()
        let sender = self.sender!
        let queue = self.queue!
        await sender.drain(queue: queue) { reply in
            sends.texts.append(reply.text)
            if sends.texts.count == 1 {
                // Typed while the oldest answer is being dispatched.
                sends.entries.append(
                    await sender.reply(conversationID: "c1", text: "newest", queue: queue, send: nil)
                )
            }
        }

        let newest = try XCTUnwrap(sends.entries.first ?? nil)
        XCTAssertEqual(sends.texts.count, NotificationReplyQueue.maxCount)
        XCTAssertEqual(queue.pending().map(\.messageID), [newest.messageID])
        XCTAssertEqual(notices.posted, [.init(reason: .waiting, reply: newest)])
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

    /// Task 930: a foreground drain's refusal and an expiry keep the
    /// words as failed, out of `pending`, and a reconnect drain does
    /// not resend them; only the owner's retry or dismiss takes them.
    func testRefusedAndExpiredRepliesStayFailedAndAreNotResent() async throws {
        let now = Date()
        let old = QueuedNotificationReply(conversationID: "c1", text: "old",
            queuedAt: now.addingTimeInterval(-NotificationReplyQueue.lifetime - 60))
        let refused = QueuedNotificationReply(conversationID: "c1", text: "refused", queuedAt: now)
        for entry in [old, refused] { try queue.enqueue(entry) }
        let sends = SendRecorder()
        await sender.drain(queue: queue, now: now) { reply in
            sends.texts.append(reply.text)
            throw MaxClientError.http(statusCode: 404, body: "")
        }
        XCTAssertEqual(queue.pending(now: now), [])
        XCTAssertEqual(queue.failed().map(\.text), ["old", "refused"])
        await sender.drain(queue: queue, now: now) { sends.texts.append($0.text) }
        XCTAssertEqual(sends.texts, ["refused"])
        XCTAssertEqual(queue.failed().count, 2)
    }

    /// Task 930 stored shape, both ways: no `failedAt` is waiting.
    func testFailedAtDecodesBothWays() throws {
        let id = UUID()
        let legacy = #"{"conversationID":"c1","text":"hi","messageID":"\#(id.uuidString)","queuedAt":0}"#
        let decoded = try JSONDecoder().decode(QueuedNotificationReply.self, from: Data(legacy.utf8))
        XCTAssertNil(decoded.failedAt)
        var failed = decoded
        failed.failedAt = Date(timeIntervalSince1970: 60)
        let again = try JSONDecoder().decode(QueuedNotificationReply.self,
            from: JSONEncoder().encode(failed))
        XCTAssertEqual(again, failed)
    }

    /// Task 936: failed entries live outside the dispatch folder, so
    /// the pre-930 reader (fixture below, stable-20261216), which
    /// ignores `failedAt`, never auto-sends or expires them; a waiting
    /// control entry still goes out through it (fake delivery).
    func testAFailedReplyIsNeverDispatchedByTheOldReader() throws {
        let now = Date()
        let fresh = QueuedNotificationReply(conversationID: "c1", text: "refused", queuedAt: now)
        let stale = QueuedNotificationReply(conversationID: "c1", text: "expired",
            queuedAt: now.addingTimeInterval(-NotificationReplyQueue.lifetime - 60))
        let waiting = QueuedNotificationReply(conversationID: "c1", text: "waiting", queuedAt: now)
        for entry in [fresh, stale, waiting] { try queue.enqueue(entry) }
        queue.markFailed(messageID: fresh.messageID, at: now)
        queue.markFailed(messageID: stale.messageID, at: now)
        // A 930 build's leftover: failed entry still in the queue folder.
        let leftover = QueuedNotificationReply(conversationID: "gone", text: "leftover",
            queuedAt: now, failedAt: now)
        try JSONEncoder().encode(leftover).write(to: queue.store.url(for: leftover.messageID))
        XCTAssertEqual(Set(queue.failed().map(\.text)), ["refused", "expired", "leftover"])
        var sent: [String] = []
        OldReplyDispatcher(directory: directory).dispatch(now: now) { sent.append($0.text) }
        XCTAssertEqual(sent, ["waiting"])
        XCTAssertEqual(Set(queue.failed().map(\.text)), ["refused", "expired", "leftover"])
    }

    /// Task 936: crash mid-move; reconcile keeps the newer stamp.
    func testReconcileKeepsTheNewerCopy() throws {
        let now = Date()
        let entry = QueuedNotificationReply(conversationID: "c1", text: "both", queuedAt: now)
        try queue.enqueue(entry)
        queue.markFailed(messageID: entry.messageID, at: now.addingTimeInterval(10))
        try queue.store.save(entry)  // crash before the queue copy went
        XCTAssertEqual(queue.pending(now: now), [])
        XCTAssertEqual(queue.failed().map(\.messageID), [entry.messageID])
        var retried = entry
        retried.queuedAt = now.addingTimeInterval(20)
        try queue.store.save(retried)  // crash before the failed copy went
        XCTAssertEqual(queue.pending(now: now).map(\.messageID), [entry.messageID])
        XCTAssertEqual(queue.failed(), [])
    }

    /// Task 936: one claim; a racing drain sends nothing.
    func testOneClaimStopsARacingDrain() async throws {
        let entry = QueuedNotificationReply(conversationID: "c1", text: "once")
        try queue.enqueue(entry)
        let claim = try XCTUnwrap(queue.claim(messageID: entry.messageID))
        XCTAssertNil(queue.claim(messageID: entry.messageID))
        let sends = SendRecorder()
        await sender.drain(queue: queue) { sends.ids.append($0.messageID) }
        XCTAssertEqual(sends.ids, [])
        claim.release()
        await sender.drain(queue: queue) { sends.ids.append($0.messageID) }
        XCTAssertEqual(sends.ids, [entry.messageID])
    }

    /// Task 955: markFailed hides by rename first, stamps after.
    /// Interrupted after the rename, the old reader (fixture below)
    /// sends only the waiting control; the unstamped entry in
    /// `failed/` still reads failed, and the stamp step that
    /// follows changes nothing for the old reader either.
    func testAnInterruptedMarkFailedIsInvisibleToTheOldReader() throws {
        let now = Date()
        let refused = QueuedNotificationReply(conversationID: "c1", text: "refused", queuedAt: now)
        let waiting = QueuedNotificationReply(conversationID: "c1", text: "waiting", queuedAt: now)
        for entry in [refused, waiting] { try queue.enqueue(entry) }
        // Step 1 alone, as a crash between the steps leaves it.
        XCTAssertTrue(queue.store.moveToFailed(messageID: refused.messageID))
        XCTAssertEqual(queue.failed().map(\.text), ["refused"])
        XCTAssertNil(queue.failed().first?.failedAt)
        XCTAssertEqual(queue.pending(now: now).map(\.text), ["waiting"])
        var sent: [String] = []
        OldReplyDispatcher(directory: directory).dispatch(now: now) { sent.append($0.text) }
        XCTAssertEqual(sent, ["waiting"])
        // Step 2: the rewrite stamps failedAt inside `failed/`.
        var stamped = refused
        stamped.failedAt = now
        try queue.store.save(stamped)
        OldReplyDispatcher(directory: directory).dispatch(now: now) { sent.append($0.text) }
        XCTAssertEqual(sent, ["waiting"])
        XCTAssertEqual(queue.failed(), [stamped])
    }

    /// Task 955: two drains race on one entry and the first finishes
    /// between the second's load and its claim. The second's claim
    /// re-reads, finds the entry gone (or changed), and skips:
    /// exactly one send, and no claim left behind.
    func testAClaimOnStaleBytesSendsNothing() async throws {
        let entry = QueuedNotificationReply(conversationID: "c1", text: "once")
        try queue.enqueue(entry)
        let snapshot = try XCTUnwrap(queue.pending().first)
        let sends = SendRecorder()
        await sender.drain(queue: queue) { sends.ids.append($0.messageID) }
        XCTAssertEqual(sends.ids, [entry.messageID])
        XCTAssertNil(queue.claimWaiting(snapshot))
        XCTAssertNotNil(queue.claim(messageID: entry.messageID))
        // Changed under the snapshot: also skipped, entry kept.
        let changed = QueuedNotificationReply(conversationID: "c1", text: "before")
        try queue.enqueue(changed)
        let stale = try XCTUnwrap(queue.pending().first)
        try queue.store.save(QueuedNotificationReply(
            conversationID: "c1", text: "after", messageID: changed.messageID,
            queuedAt: changed.queuedAt))
        XCTAssertNil(queue.claimWaiting(stale))
        XCTAssertEqual(queue.pending().map(\.text), ["after"])
    }

    /// Task 959: the fresh reply path re-reads after its claim,
    /// like a drain. Storing awaits the cap notice; a drain that
    /// claims, sends and removes the fresh entry in that await
    /// leaves nothing for the fresh path to send again, and no
    /// waiting notice is posted for a reply already delivered.
    func testAFreshReplyADrainAlreadySentIsNotSentAgain() async throws {
        let now = Date()
        for index in 0..<NotificationReplyQueue.maxCount {
            try queue.enqueue(QueuedNotificationReply(
                conversationID: "c1", text: "old \(index)",
                queuedAt: now.addingTimeInterval(Double(index - NotificationReplyQueue.maxCount))))
        }
        let sends = SendRecorder()
        var drained = false
        notices.onPost = { _ in
            guard !drained else { return }
            drained = true
            // The other process: its own queue and sender, same files.
            let otherQueue = NotificationReplyQueue(
                store: NotificationReplyStore(directory: self.directory))
            let other = NotificationReplySender(notices: self.notices)
            await other.drain(queue: otherQueue, now: now) { sends.texts.append($0.text) }
        }
        await sender.reply(
            conversationID: "c1", text: "fresh", queue: queue, now: now
        ) { sends.texts.append($0.text) }
        XCTAssertTrue(drained)
        XCTAssertEqual(sends.texts.filter { $0 == "fresh" }.count, 1)
        XCTAssertEqual(queue.pending(now: now), [])
        // Only the cap's not-sent notice for the pushed-out oldest.
        XCTAssertEqual(notices.posted.map(\.reason), [.notSent])
        XCTAssertEqual(notices.posted.first?.reply.text, "old 0")
    }

    /// Task 959: claim ownership is a flock held on an open fd, so
    /// two claimants racing on one message give exactly one holder,
    /// however often they race; the loser holds nothing to release.
    func testRacingClaimantsGetExactlyOneHolder() throws {
        let entry = QueuedNotificationReply(conversationID: "c1", text: "once")
        try queue.enqueue(entry)
        let first = queue!
        let other = NotificationReplyQueue(store: NotificationReplyStore(directory: directory))
        for _ in 0..<50 {
            let box = ClaimRaceBox()
            DispatchQueue.concurrentPerform(iterations: 2) { turn in
                let won = (turn == 0 ? first : other).claim(messageID: entry.messageID)
                box.record(won)
            }
            XCTAssertEqual(box.holders.count, 1)
            box.holders.forEach { $0.release() }
        }
    }

    /// Task 959: a holder that dies (its fd closes with no release)
    /// frees the claim at once; no age-based takeover is waited out.
    func testADeadHolderFreesTheClaimAtOnce() throws {
        let entry = QueuedNotificationReply(conversationID: "c1", text: "once")
        try queue.enqueue(entry)
        var claim: NotificationReplyClaim? = queue.claim(messageID: entry.messageID)
        XCTAssertNotNil(claim)
        XCTAssertNil(queue.claim(messageID: entry.messageID))
        claim = nil
        let next = try XCTUnwrap(queue.claim(messageID: entry.messageID))
        next.release()
    }

    /// Task 959: only the holder releases. A non-holder has no claim
    /// to present, releasing another message's claim or releasing
    /// twice frees nothing, and an old build's fresh token claim
    /// (no lock held) is honoured until it is ten minutes old.
    func testOnlyTheHolderReleases() throws {
        let entry = QueuedNotificationReply(conversationID: "c1", text: "once")
        let otherEntry = QueuedNotificationReply(conversationID: "c1", text: "twice")
        try queue.enqueue(entry)
        try queue.enqueue(otherEntry)
        let claim = try XCTUnwrap(queue.claim(messageID: entry.messageID))
        XCTAssertNil(queue.claim(messageID: entry.messageID))
        let otherClaim = try XCTUnwrap(queue.claim(messageID: otherEntry.messageID))
        otherClaim.release()
        otherClaim.release()
        XCTAssertNil(queue.claim(messageID: entry.messageID))
        claim.release()
        claim.release()
        let again = try XCTUnwrap(queue.claim(messageID: entry.messageID))
        again.release()
        // An old build's token in the file, fresh, still blocks.
        let claimFile = directory.appendingPathComponent("claims/\(entry.messageID.uuidString).claim")
        try "old-token".write(to: claimFile, atomically: false, encoding: .utf8)
        XCTAssertNil(queue.claim(messageID: entry.messageID))
        try FileManager.default.setAttributes(
            [.modificationDate: Date().addingTimeInterval(-601)], ofItemAtPath: claimFile.path)
        let taken = try XCTUnwrap(queue.claim(messageID: entry.messageID))
        taken.release()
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
            // Task 754: either can arrive after maxd accepted the PUT,
            // so the entry and its id stay for an idempotent replay.
            MaxClientError.invalidResponse,
            MaxClientError.decodingFailed(detail: "bad body", codingPath: "", typeName: ""),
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
        ]
        for error in refused {
            XCTAssertEqual(notificationReplySendOutcome(for: error), .refused, "\(error)")
        }
    }
}

/// A failure that is not maxd answering, as when no client can be built.
private struct NoClientError: Error {}

/// Records the notices instead of posting them. `onPost` runs
/// inside the post, so a test can land another actor in the await
/// a caller is suspended on.
@MainActor
final class RecordedReplyNotices: NotificationReplyNoticePosting {
    var posted: [NotificationReplyNotice] = []
    var removed: [UUID] = []
    var onPost: (@MainActor (NotificationReplyNotice) async -> Void)?

    func post(_ notice: NotificationReplyNotice) async {
        posted.append(notice)
        await onPost?(notice)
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
    var entries: [QueuedNotificationReply?] = []
}

/// Pre-930 reader/dispatcher from stable-20261216 (fab58a95): no
/// `failedAt`, expiry-only filter, expired removed, rest sent; fake.
private struct OldReplyDispatcher {
    struct Entry: Codable {
        let conversationID: String
        let text: String
        let messageID: UUID
        let queuedAt: Date
        let localOrigin: String?
    }
    let directory: URL
    func load() -> [Entry] {
        let files = (try? FileManager.default.contentsOfDirectory(
            at: directory, includingPropertiesForKeys: nil)) ?? []
        return files.compactMap { file in
            guard file.pathExtension == "json",
                let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent),
                let data = try? Data(contentsOf: file),
                let entry = try? JSONDecoder().decode(Entry.self, from: data),
                entry.messageID == id
            else { return nil }
            return entry
        }.sorted { ($0.queuedAt, $0.messageID.uuidString) < ($1.queuedAt, $1.messageID.uuidString) }
    }
    func dispatch(now: Date, send: (Entry) -> Void) {
        for entry in load() {
            let file = directory.appendingPathComponent(entry.messageID.uuidString)
                .appendingPathExtension("json")
            if abs(now.timeIntervalSince(entry.queuedAt)) <= 24 * 60 * 60 { send(entry) }
            try? FileManager.default.removeItem(at: file)
        }
    }
}

/// Collects the winners of a claim race from both threads.
private final class ClaimRaceBox: @unchecked Sendable {
    private let lock = NSLock()
    private(set) var holders: [NotificationReplyClaim] = []

    func record(_ claim: NotificationReplyClaim?) {
        guard let claim else { return }
        lock.lock()
        holders.append(claim)
        lock.unlock()
    }
}
