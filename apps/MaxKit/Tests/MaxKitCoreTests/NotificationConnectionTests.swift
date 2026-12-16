import Foundation
import XCTest
@testable import MaxKitCore

final class NotificationConnectionTests: XCTestCase {
    private final class Client {}

    /// Task 788: a slow poll must not restore a client after a newer
    /// poll verified its replacement or established the engine was away.
    func testOnlyTheMostRecentPollPublishesOrClearsTheClient() {
        var connection = NotificationConnection<Client>()
        let old = Client()
        let current = Client()
        let first = connection.beginPoll()
        let second = connection.beginPoll()
        XCTAssertTrue(connection.finishPoll(second, client: current, origin: "scope"))
        XCTAssertFalse(connection.finishPoll(first, client: old, origin: "scope"))
        XCTAssertFalse(connection.finishPoll(first))
        XCTAssertTrue(connection.client(for: "scope") === current)

        XCTAssertTrue(connection.finishPoll(connection.beginPoll()))
        XCTAssertNil(connection.client(for: "scope"))
        XCTAssertFalse(connection.finishPoll(second, client: current, origin: "scope"))
        XCTAssertNil(connection.client(for: "scope"))
    }

    /// The audit found the same loopback URL could now answer for a new
    /// local row. A verified client selects only work affixed to its scope.
    func testSameEndpointCannotRedirectOldOrUnboundWork() {
        func origin(_ id: Int, _ created: String, _ environment: String) -> String {
            String(decoding: notificationOriginBytes(
                endpoint: "http://127.0.0.1:8770", environment: environment,
                deviceID: id, createdAt: created
            ), as: UTF8.self)
        }
        let same = origin(1, "original", "owner")
        let replacement = origin(1, "new row", "owner")
        XCTAssertNotEqual(same, origin(2, "original", "owner"))
        XCTAssertNotEqual(same, origin(1, "original", "fixture"))
        XCTAssertNotEqual(same, replacement)

        var connection = NotificationConnection<Client>()
        let first = Client()
        XCTAssertTrue(connection.finishPoll(connection.beginPoll(), client: first, origin: same))
        XCTAssertTrue(connection.client(for: same) === first)
        let reconnected = Client()
        XCTAssertTrue(connection.finishPoll(connection.beginPoll(), client: reconnected, origin: same))
        XCTAssertTrue(connection.client(for: same) === reconnected)
        let otherOwner = Client()
        XCTAssertTrue(connection.finishPoll(connection.beginPoll(), client: otherOwner, origin: replacement))
        XCTAssertNil(connection.client(for: same))
        XCTAssertNil(connection.client(for: nil))
        XCTAssertTrue(connection.client(for: replacement) === otherOwner)
    }
}
