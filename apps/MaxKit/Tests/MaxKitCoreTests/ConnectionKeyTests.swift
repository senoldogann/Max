import XCTest
@testable import MaxKitCore

/// The key a screen follows to rebuild its sessions, and the rule that
/// only a connection that is away keeps them.
final class ConnectionKeyTests: XCTestCase {

    /// An engine restart keeps the token, so coming back from offline must
    /// read as a change on its own; otherwise the old sessions stay.
    func testReturnFromOfflineWithTheSameTokenIsAChange() {
        XCTAssertNotEqual(
            ConnectionKey(phase: .offline, token: nil),
            ConnectionKey(phase: .connected, token: "token")
        )
    }

    func testTheSameStateAndTokenIsNotAChange() {
        XCTAssertEqual(
            ConnectionKey(phase: .connected, token: "token"),
            ConnectionKey(phase: .connected, token: "token")
        )
        XCTAssertEqual(
            ConnectionKey(phase: .offline, token: nil),
            ConnectionKey(phase: .offline, token: nil)
        )
    }

    func testAnotherTokenIsAChange() {
        XCTAssertNotEqual(
            ConnectionKey(phase: .connected, token: "token"),
            ConnectionKey(phase: .connected, token: "other")
        )
    }

    /// A reconnect that stays connected but lands on another endpoint
    /// keeps phase and token; without the endpoint in the key the
    /// profile segments kept their sessions on the first client
    /// (task 433, N-H-3).
    func testAnotherEndpointWithTheSameTokenIsAChange() {
        XCTAssertNotEqual(
            ConnectionKey(phase: .connected, token: "token", endpoint: "https://mac-a"),
            ConnectionKey(phase: .connected, token: "token", endpoint: "https://mac-b")
        )
        XCTAssertEqual(
            ConnectionKey(phase: .connected, token: "token", endpoint: "https://mac-a"),
            ConnectionKey(phase: .connected, token: "token", endpoint: "https://mac-a")
        )
    }

    func testAClosedConnectionDiffersFromAwayAndFromLive() {
        let closed = ConnectionKey(phase: .closed, token: nil)
        XCTAssertNotEqual(closed, ConnectionKey(phase: .offline, token: nil))
        XCTAssertNotEqual(closed, ConnectionKey(phase: .connected, token: "token"))
    }

    func testOnlyAnAwayConnectionKeepsSessions() {
        XCTAssertTrue(ConnectionKey(phase: .offline, token: nil).keepsSessions)
        XCTAssertFalse(ConnectionKey(phase: .connected, token: "token").keepsSessions)
        XCTAssertFalse(ConnectionKey(phase: .closed, token: nil).keepsSessions)
    }
}
