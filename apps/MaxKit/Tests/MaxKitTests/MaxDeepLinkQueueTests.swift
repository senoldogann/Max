import XCTest
@testable import MaxKit

/// The waiting links: order, and what the cap drops.
final class MaxDeepLinkQueueTests: XCTestCase {

    func testDrainReturnsTheLinksInOrder() {
        var queue = MaxDeepLinkQueue()
        queue.append(.show(.chat))
        queue.append(.show(.goals))
        queue.append(.show(.feed))

        XCTAssertEqual(queue.drain(), [.show(.chat), .show(.goals), .show(.feed)])
    }

    func testDrainEmptiesTheQueue() {
        var queue = MaxDeepLinkQueue()
        queue.append(.show(.chat))
        _ = queue.drain()

        XCTAssertEqual(queue.drain(), [])
    }

    func testDrainingAnEmptyQueueIsEmpty() {
        var queue = MaxDeepLinkQueue()
        XCTAssertEqual(queue.drain(), [])
    }

    func testTheCapKeepsTheNewestLinks() {
        var queue = MaxDeepLinkQueue()
        queue.append(.show(.chat))
        for _ in 0..<MaxDeepLinkQueue.capacity {
            queue.append(.show(.goals))
        }

        let drained = queue.drain()
        XCTAssertEqual(drained.count, MaxDeepLinkQueue.capacity)
        XCTAssertEqual(drained.last, .show(.goals))
        XCTAssertFalse(drained.contains(.show(.chat)), "The oldest link is the one the cap drops")
    }

    func testTheQueueHoldsExactlyTheCap() {
        var queue = MaxDeepLinkQueue()
        for _ in 0..<MaxDeepLinkQueue.capacity {
            queue.append(.show(.chat))
        }
        XCTAssertEqual(queue.links.count, MaxDeepLinkQueue.capacity)
    }
}

/// The links a root view holds until its chat session exists: a
/// cold-start Siri ask waits instead of dropping (task 751).
final class PendingSessionLinksTests: XCTestCase {

    func testAnAskWaitsWhileThereIsNoSession() throws {
        var pending = PendingSessionLinks()
        let question = try XCTUnwrap(MaxQuestion("cold start"))

        XCTAssertEqual(pending.offer(.ask(question), sessionReady: false), [])
        XCTAssertEqual(pending.waitingLinks, [.ask(question)])
    }

    func testAConversationWaitsWhileThereIsNoSession() {
        var pending = PendingSessionLinks()

        XCTAssertEqual(
            pending.offer(.conversation("chat-1", runID: "run-1"), sessionReady: false), []
        )
        XCTAssertEqual(pending.waitingLinks, [.conversation("chat-1", runID: "run-1")])
    }

    func testAShowIsHandledAtOnceWithoutASession() {
        var pending = PendingSessionLinks()

        XCTAssertEqual(pending.offer(.show(.goals), sessionReady: false), [.show(.goals)])
        XCTAssertEqual(pending.waitingLinks, [])
    }

    func testWaitingLinksAreHandledInOrderWhenTheSessionArrives() throws {
        var pending = PendingSessionLinks()
        let question = try XCTUnwrap(MaxQuestion("first"))
        _ = pending.offer(.ask(question), sessionReady: false)
        _ = pending.offer(.conversation("chat-1", runID: nil), sessionReady: false)

        XCTAssertEqual(
            pending.sessionBecameReady(),
            [.ask(question), .conversation("chat-1", runID: nil)]
        )
        XCTAssertEqual(pending.sessionBecameReady(), [], "No link is handled twice")
    }

    func testAShowDoesNotTakeTheWaitingAskWithIt() throws {
        var pending = PendingSessionLinks()
        let question = try XCTUnwrap(MaxQuestion("waiting"))
        _ = pending.offer(.ask(question), sessionReady: false)

        XCTAssertEqual(pending.offer(.show(.feed), sessionReady: false), [.show(.feed)])
        XCTAssertEqual(pending.sessionBecameReady(), [.ask(question)])
    }

    func testALinkOfferedWithASessionIsHandledBehindTheWaitingOnes() throws {
        var pending = PendingSessionLinks()
        let waiting = try XCTUnwrap(MaxQuestion("waiting"))
        let fresh = try XCTUnwrap(MaxQuestion("fresh"))
        _ = pending.offer(.ask(waiting), sessionReady: false)

        XCTAssertEqual(
            pending.offer(.ask(fresh), sessionReady: true),
            [.ask(waiting), .ask(fresh)]
        )
        XCTAssertEqual(pending.waitingLinks, [])
    }

    func testTheWaitKeepsOnlyTheNewestLinks() throws {
        var pending = PendingSessionLinks()
        let oldest = try XCTUnwrap(MaxQuestion("oldest"))
        _ = pending.offer(.ask(oldest), sessionReady: false)
        for _ in 0..<MaxDeepLinkQueue.capacity {
            _ = pending.offer(.conversation("chat-1", runID: nil), sessionReady: false)
        }

        XCTAssertEqual(pending.waitingLinks.count, MaxDeepLinkQueue.capacity)
        XCTAssertFalse(pending.waitingLinks.contains(.ask(oldest)))
    }
}
