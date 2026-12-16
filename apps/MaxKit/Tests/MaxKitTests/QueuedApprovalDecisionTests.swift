import Foundation
import XCTest
@testable import MaxKit

/// The persistent queue behind a notification Allow or Deny that could
/// not be sent yet (tasks 505 and 509): it survives a restart, sends
/// each answer once, and drops it once maxd delivers or refuses it.
final class QueuedApprovalDecisionTests: XCTestCase {
    private var defaults: UserDefaults!
    private var suiteName: String!

    override func setUp() {
        super.setUp()
        suiteName = "QueuedApprovalDecisionTests-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suiteName)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suiteName)
        defaults = nil
        suiteName = nil
        super.tearDown()
    }

    func testQueueSurvivesRestart() {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a2", allow: true))

        // A new store over the same defaults is the next process.
        let restarted = ApprovalDecisionQueue(defaults: defaults)
        XCTAssertEqual(
            restarted.pending().map { ($0.approvalID, $0.allow) }.map { "\($0.0):\($0.1)" },
            ["a1:false", "a2:true"]
        )
    }

    func testNewerTapOnSameApprovalReplacesOlderAnswer() {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a2", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: true))

        XCTAssertEqual(
            queue.pending().map { "\($0.approvalID):\($0.allow)" },
            ["a1:true", "a2:false"]
        )
    }

    func testFlushSendsEachDecisionOnceAndDropsDeliveredAndRefused() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a2", allow: true))

        var sent: [String] = []
        await queue.flush { decision in
            sent.append(decision.approvalID)
            return decision.approvalID == "a1" ? .delivered : .refused
        }
        XCTAssertEqual(sent, ["a1", "a2"])
        XCTAssertEqual(queue.pending(), [])

        // A second flush on the next connection sends nothing again.
        await queue.flush { decision in
            sent.append(decision.approvalID)
            return .delivered
        }
        XCTAssertEqual(sent, ["a1", "a2"])
    }

    func testFlushKeepsRetryLaterEntryWithoutBlockingTheRest() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a2", allow: true))

        var sent: [String] = []
        await queue.flush { decision in
            sent.append(decision.approvalID)
            return decision.approvalID == "a1" ? .retryLater : .delivered
        }
        // One stuck entry does not block the answer behind it: a2 was
        // still sent and delivered, a1 stays queued for the next
        // connection.
        XCTAssertEqual(sent, ["a1", "a2"])
        XCTAssertEqual(queue.pending().map(\.approvalID), ["a1"])

        await queue.flush { _ in .retryLater }
        XCTAssertEqual(queue.pending().map(\.approvalID), ["a1"])

        await queue.flush { _ in .delivered }
        XCTAssertEqual(queue.pending(), [])
    }

    func testClearEmptiesTheQueue() {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.clear()
        XCTAssertEqual(ApprovalDecisionQueue(defaults: defaults).pending(), [])
    }

    func testUnreadableStoredDataReadsAsEmptyQueueAndIsCleared() {
        defaults.set(Data("not json".utf8), forKey: ApprovalDecisionQueue.defaultsKey)
        XCTAssertEqual(ApprovalDecisionQueue(defaults: defaults).pending(), [])
        // Cleared, so the corrupt data is not re-read (and re-logged) on
        // every launch.
        XCTAssertNil(defaults.data(forKey: ApprovalDecisionQueue.defaultsKey))
    }

    func testSendOutcomeClassification() {
        // The Mac unreachable, or this build refused with a 426: keep.
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: URLError(.cannotConnectToHost)), .retryLater
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.http(statusCode: 502, body: "")),
            .retryLater
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.updateNeeded(body: "")),
            .retryLater
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.http(statusCode: 426, body: "")),
            .retryLater
        )
        // maxd answered and refused: already decided, not allowed, or a
        // 5xx from a maxd that did answer. Only unreachable and 426 queue.
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.http(statusCode: 500, body: "")),
            .refused
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.invalidResponse), .refused
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.http(statusCode: 409, body: "")),
            .refused
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.http(statusCode: 403, body: "")),
            .refused
        )
        // Refusals and answers from a maxd that did answer never queue:
        // 401, 404, 422 and 503 included.
        for statusCode in [401, 404, 422, 503] {
            XCTAssertEqual(
                approvalDecisionSendOutcome(
                    for: MaxClientError.http(statusCode: statusCode, body: "")
                ),
                .refused,
                "status \(statusCode)"
            )
        }
        // Could-not-reach queues: tailnet unreachable and a timeout.
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: MaxClientError.tailnetUnreachable), .retryLater
        )
        XCTAssertEqual(
            approvalDecisionSendOutcome(for: URLError(.timedOut)), .retryLater
        )
    }

    func testExpiredEntriesDropUnsentAndAreReported() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        let now = Date()
        queue.enqueue(
            QueuedApprovalDecision(
                approvalID: "old", allow: false,
                queuedAt: now.addingTimeInterval(-ApprovalDecisionQueue.maxAge - 1)
            ),
            now: now
        )
        queue.enqueue(QueuedApprovalDecision(approvalID: "fresh", allow: true), now: now)
        // Expired entries are not pending, even before a flush.
        XCTAssertEqual(queue.pending(now: now).map(\.approvalID), ["fresh"])

        var sent: [String] = []
        let expired = await queue.flush(now: now) { decision in
            sent.append(decision.approvalID)
            return .delivered
        }
        XCTAssertEqual(sent, ["fresh"])
        XCTAssertEqual(expired, ["old"])
        XCTAssertEqual(queue.pending(now: now), [])
    }

    func testCapPushesTheOldestOut() {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        var dropped: [String] = []
        for index in 0...ApprovalDecisionQueue.maxCount {
            dropped += queue.enqueue(
                QueuedApprovalDecision(approvalID: "a\(index)", allow: false)
            )
        }
        XCTAssertEqual(dropped, ["a0"])
        XCTAssertEqual(queue.pending().count, ApprovalDecisionQueue.maxCount)
        XCTAssertEqual(queue.pending().first?.approvalID, "a1")
    }

    func testEntryWithoutADateReadsAsExpired() throws {
        // Queued before expiry existed: no queuedAt in the stored JSON.
        let legacy = Data(#"[{"approvalID":"a1","allow":true}]"#.utf8)
        defaults.set(legacy, forKey: ApprovalDecisionQueue.defaultsKey)
        let queue = ApprovalDecisionQueue(defaults: defaults)
        XCTAssertEqual(queue.pending(), [])
    }

    /// The task 788 audit found an old send completion removing a newer
    /// tap by id. Hold the send until another writer has replaced it.
    @MainActor
    func testFlushRetiresOnlyTheRevisionItSent() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        let writer = ApprovalDecisionQueue(defaults: defaults)
        let now = Date(timeIntervalSinceReferenceDate: 123)
        let first = QueuedApprovalDecision(approvalID: "a", allow: true, queuedAt: now)
        let replacement = QueuedApprovalDecision(approvalID: "a", allow: false, queuedAt: now)
        for outcome in [ApprovalDecisionSendOutcome.delivered, .refused, .retryLater] {
            queue.enqueue(first)
            var attempts: [QueuedApprovalDecision] = []
            _ = await queue.flush(now: now) { decision in
                attempts.append(decision)
                await Task { @MainActor in
                    _ = writer.enqueue(replacement)
                }.value
                return outcome
            }
            XCTAssertEqual(attempts, [first])
            XCTAssertEqual(writer.pending(now: now), [replacement])
            _ = await writer.flush(now: now) { decision in
                attempts.append(decision)
                return .delivered
            }
            XCTAssertEqual(attempts, [first, replacement])
            XCTAssertEqual(queue.pending(now: now), [])
        }
    }

    /// The same audit found the rest of the snapshot could be stale by
    /// the time its turn arrived. Do not send withdrawn or replaced taps.
    @MainActor
    func testFlushSkipsSupersededEntriesAndLeavesNewWorkForNextPass() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        let writer = ApprovalDecisionQueue(defaults: defaults)
        for id in ["first", "changed", "removed", "last"] {
            queue.enqueue(QueuedApprovalDecision(approvalID: id, allow: true))
        }
        let changed = QueuedApprovalDecision(approvalID: "changed", allow: false)
        let added = QueuedApprovalDecision(approvalID: "added", allow: true)
        var sent: [String] = []
        _ = await queue.flush { decision in
            sent.append(decision.approvalID)
            if decision.approvalID == "first" {
                writer.enqueue(changed)
                writer.remove(approvalID: "removed")
                writer.enqueue(added)
            }
            return .delivered
        }
        XCTAssertEqual(sent, ["first", "last"])
        XCTAssertEqual(writer.pending(), [changed, added])
    }

    /// Task 788: even byte-identical answers reinserted after a clear
    /// belong to a different queue lifetime, not the suspended flush.
    func testClearedSnapshotDoesNotOwnIdenticalReinsertions() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        let first = QueuedApprovalDecision(approvalID: "first", allow: true)
        let second = QueuedApprovalDecision(approvalID: "second", allow: false)
        queue.enqueue(first)
        queue.enqueue(second)
        var sent: [QueuedApprovalDecision] = []
        _ = await queue.flush { decision in
            sent.append(decision)
            if decision == first {
                queue.clear()
                queue.enqueue(first)
                queue.enqueue(second)
            }
            return .refused
        }
        XCTAssertEqual(sent, [first])
        XCTAssertEqual(queue.pending(), [first, second])
    }

    /// Task 788: an entry saved by a previous build still flushes once.
    func testDatedEntryWithoutARevisionSurvivesUpgrade() async {
        let legacy = Data(#"[{"approvalID":"a1","allow":true,"queuedAt":123}]"#.utf8)
        defaults.set(legacy, forKey: ApprovalDecisionQueue.defaultsKey)
        let queue = ApprovalDecisionQueue(defaults: defaults)
        let now = Date(timeIntervalSinceReferenceDate: 123)
        var sent: [String] = []
        _ = await queue.flush(now: now) { decision in
            sent.append(decision.approvalID)
            return .delivered
        }
        XCTAssertEqual(sent, ["a1"])
        XCTAssertEqual(queue.pending(now: now), [])
    }
}
