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
}
