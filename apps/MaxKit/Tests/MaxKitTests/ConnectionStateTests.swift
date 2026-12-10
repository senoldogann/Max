import XCTest
@testable import MaxKit

/// The connection state machine: online to lost to back, and the rejected
/// token that asks for a fresh client instead of a poll.
final class ConnectionStateTests: XCTestCase {

    func testLiveStaysLiveWhenReachable() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .live, signal: .reachable),
            .live
        )
    }

    func testLiveGoesLostWhenUnreachable() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .live, signal: .unreachable),
            .lost
        )
    }

    func testLiveGoesStaleWhenUnauthorized() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .live, signal: .unauthorized),
            .staleToken
        )
    }

    func testLostComesBackWhenReachable() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .lost, signal: .reachable),
            .live
        )
    }

    func testLostStaysLostWhenUnreachable() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .lost, signal: .unreachable),
            .lost
        )
    }

    func testLostGoesStaleWhenUnauthorized() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .lost, signal: .unauthorized),
            .staleToken
        )
    }

    func testStaleComesBackWhenReachable() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .staleToken, signal: .reachable),
            .live
        )
    }

    func testStaleGoesLostWhenUnreachable() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .staleToken, signal: .unreachable),
            .lost
        )
    }

    func testStaleStaysStaleWhenUnauthorized() {
        XCTAssertEqual(
            resolveConnectionTransition(state: .staleToken, signal: .unauthorized),
            .staleToken
        )
    }
}
