import XCTest
@testable import MaxKit

/// The inbox an intent writes to and a root view reads.
@MainActor
final class MaxDeepLinkInboxTests: XCTestCase {

    func testADeliveredLinkWaitsForTheView() {
        let inbox = MaxDeepLinkInbox()
        inbox.deliver(.show(.goals))

        XCTAssertEqual(inbox.deliveredCount, 1)
        XCTAssertEqual(inbox.take(), [.show(.goals)])
    }

    func testTakeEmptiesTheInbox() {
        let inbox = MaxDeepLinkInbox()
        inbox.deliver(.show(.chat))
        _ = inbox.take()

        XCTAssertEqual(inbox.take(), [])
        XCTAssertEqual(inbox.waitingLinks, [])
    }

    func testEveryDeliveryCountsEvenWhenTheLinkRepeats() {
        let inbox = MaxDeepLinkInbox()
        inbox.deliver(.show(.chat))
        inbox.deliver(.show(.chat))

        XCTAssertEqual(inbox.deliveredCount, 2)
        XCTAssertEqual(inbox.take(), [.show(.chat), .show(.chat)])
    }

    func testLinksKeepTheOrderTheyWereDeliveredIn() throws {
        let inbox = MaxDeepLinkInbox()
        let question = try XCTUnwrap(MaxQuestion("first"))
        inbox.deliver(.ask(question))
        inbox.deliver(.show(.schedules))

        XCTAssertEqual(inbox.take(), [.ask(question), .show(.schedules)])
    }

    func testTheCapDropsTheOldestWaitingLink() {
        let inbox = MaxDeepLinkInbox()
        inbox.deliver(.show(.chat))
        for _ in 0..<MaxDeepLinkQueue.capacity {
            inbox.deliver(.show(.goals))
        }

        let taken = inbox.take()
        XCTAssertEqual(taken.count, MaxDeepLinkQueue.capacity)
        XCTAssertEqual(taken.last, .show(.goals))
        XCTAssertFalse(taken.contains(.show(.chat)))
        XCTAssertEqual(inbox.deliveredCount, MaxDeepLinkQueue.capacity + 1)
    }

    func testTwoInboxesDoNotShareTheirLinks() {
        let first = MaxDeepLinkInbox()
        let second = MaxDeepLinkInbox()
        first.deliver(.show(.feed))

        XCTAssertEqual(second.take(), [])
        XCTAssertEqual(first.take(), [.show(.feed)])
    }
}
