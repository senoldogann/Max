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
