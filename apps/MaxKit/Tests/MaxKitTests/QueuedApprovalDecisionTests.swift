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
            restarted.pending(),
            [
                QueuedApprovalDecision(approvalID: "a1", allow: false),
                QueuedApprovalDecision(approvalID: "a2", allow: true),
            ]
        )
    }

    func testNewerTapOnSameApprovalReplacesOlderAnswer() {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a2", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: true))

        XCTAssertEqual(
            queue.pending(),
            [
                QueuedApprovalDecision(approvalID: "a1", allow: true),
                QueuedApprovalDecision(approvalID: "a2", allow: false),
            ]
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

    func testFlushKeepsRetryLaterEntryAndTheRestBehindIt() async {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.enqueue(QueuedApprovalDecision(approvalID: "a2", allow: true))

        var sent: [String] = []
        await queue.flush { decision in
            sent.append(decision.approvalID)
            return .retryLater
        }
        // The unreachable Mac is asked once, and both answers stay queued
        // in order for the next connection.
        XCTAssertEqual(sent, ["a1"])
        XCTAssertEqual(
            queue.pending(),
            [
                QueuedApprovalDecision(approvalID: "a1", allow: false),
                QueuedApprovalDecision(approvalID: "a2", allow: true),
            ]
        )

        await queue.flush { _ in .delivered }
        XCTAssertEqual(queue.pending(), [])
    }

    func testClearEmptiesTheQueue() {
        let queue = ApprovalDecisionQueue(defaults: defaults)
        queue.enqueue(QueuedApprovalDecision(approvalID: "a1", allow: false))
        queue.clear()
        XCTAssertEqual(ApprovalDecisionQueue(defaults: defaults).pending(), [])
    }

    func testUnreadableStoredDataReadsAsEmptyQueue() {
        defaults.set(Data("not json".utf8), forKey: ApprovalDecisionQueue.defaultsKey)
        XCTAssertEqual(ApprovalDecisionQueue(defaults: defaults).pending(), [])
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
    }
}
