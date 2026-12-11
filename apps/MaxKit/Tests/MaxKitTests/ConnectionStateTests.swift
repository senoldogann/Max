import Foundation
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

    // MARK: - Connection attempt outcomes

    func testConnectedAttemptOpensChat() {
        XCTAssertEqual(resolveConnectionAttempt(outcome: .connected), .openChat)
    }

    func testConnectionErrorAttemptOpensOffline() {
        XCTAssertEqual(resolveConnectionAttempt(outcome: .connectionError), .openOffline)
    }

    func testTokenRejectedAttemptIsUnavailable() {
        XCTAssertEqual(
            resolveConnectionAttempt(outcome: .tokenRejected),
            .unavailableTokenRejected
        )
    }

    func testHTTPErrorAttemptIsUnavailableWithItsStatusCode() {
        XCTAssertEqual(
            resolveConnectionAttempt(outcome: .httpError(statusCode: 500)),
            .unavailableHTTPError(statusCode: 500)
        )
    }

    func testOtherErrorAttemptIsUnavailable() {
        XCTAssertEqual(resolveConnectionAttempt(outcome: .otherError), .unavailableOtherError)
    }

    func testARejectedTokenPairsAgainAndOtherFailuresTryAgain() {
        XCTAssertEqual(unavailableAction(transition: .unavailableTokenRejected), .pairAgain)
        XCTAssertEqual(
            unavailableAction(transition: .unavailableHTTPError(statusCode: 502)), .tryAgain
        )
        XCTAssertEqual(unavailableAction(transition: .unavailableOtherError), .tryAgain)
        XCTAssertEqual(unavailableAction(transition: .unavailableUpdateNeeded(.mac)), .tryAgain)
        XCTAssertEqual(unavailableAction(transition: .unavailableUpdateNeeded(.app)), .tryAgain)
        XCTAssertNil(unavailableAction(transition: .openChat))
        // Offline opens the chat on its cached history, but every other
        // screen has no session, so it tries again like the failures.
        XCTAssertEqual(unavailableAction(transition: .openOffline), .tryAgain)
    }

    func testTransportFailureIsAConnectionErrorOutcome() {
        XCTAssertEqual(
            connectionAttemptOutcome(for: URLError(.cannotConnectToHost)),
            .connectionError
        )
    }

    func testUnauthorizedIsATokenRejectedOutcome() {
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.http(statusCode: 401, body: "")),
            .tokenRejected
        )
    }

    func testOtherHTTPAnswerKeepsItsStatusCode() {
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.http(statusCode: 503, body: "")),
            .httpError(statusCode: 503)
        )
    }

    func testNonHTTPFailureIsAnOtherErrorOutcome() {
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.invalidResponse),
            .otherError
        )
    }

    // MARK: - Reconnect candidates

    func testReconnectWithTheRejectedTokenStopsAsUnavailable() {
        XCTAssertEqual(
            resolveReconnectCandidate(
                trigger: .tokenRejected("rejected"), candidateToken: "rejected"
            ),
            .unavailableTokenRejected
        )
    }

    func testReconnectWithAFreshTokenStarts() {
        XCTAssertEqual(
            resolveReconnectCandidate(
                trigger: .tokenRejected("rejected"), candidateToken: "fresh"
            ),
            .start
        )
    }

    func testReconnectWithoutAKnownRejectedTokenStarts() {
        XCTAssertEqual(
            resolveReconnectCandidate(trigger: .tokenRejected(nil), candidateToken: "any"),
            .start
        )
    }

    func testReconnectWhenTheEngineCameBackStarts() {
        XCTAssertEqual(
            resolveReconnectCandidate(trigger: .engineBack, candidateToken: "same"),
            .start
        )
    }

    // MARK: - Reconnect gate

    func testFirstReconnectRequestRunsNow() {
        var gate = ReconnectGate()
        XCTAssertTrue(gate.request(.engineBack))
        XCTAssertTrue(gate.isConnecting)
        XCTAssertNil(gate.pendingTrigger)
    }

    func testSecondReconnectRequestQueuesInsteadOfRunning() {
        var gate = ReconnectGate()
        XCTAssertTrue(gate.request(.engineBack))
        XCTAssertFalse(gate.request(.tokenRejected("rejected")))
        XCTAssertEqual(gate.pendingTrigger, .tokenRejected("rejected"))
    }

    func testQueuedReconnectRunsAfterTheCurrentAttempt() {
        var gate = ReconnectGate()
        XCTAssertTrue(gate.request(.engineBack))
        XCTAssertFalse(gate.request(.tokenRejected("rejected")))
        XCTAssertEqual(gate.finish(endedUnavailable: false), .tokenRejected("rejected"))
        XCTAssertTrue(gate.isConnecting)
        XCTAssertNil(gate.pendingTrigger)
        XCTAssertNil(gate.finish(endedUnavailable: false))
        XCTAssertFalse(gate.isConnecting)
    }

    func testLatestQueuedReconnectWins() {
        var gate = ReconnectGate()
        XCTAssertTrue(gate.request(.engineBack))
        XCTAssertFalse(gate.request(.engineBack))
        XCTAssertFalse(gate.request(.tokenRejected("rejected")))
        XCTAssertEqual(gate.finish(endedUnavailable: false), .tokenRejected("rejected"))
    }

    func testUnavailableAttemptDropsTheQueuedReconnect() {
        var gate = ReconnectGate()
        XCTAssertTrue(gate.request(.tokenRejected("rejected")))
        XCTAssertFalse(gate.request(.engineBack))
        XCTAssertNil(gate.finish(endedUnavailable: true))
        XCTAssertFalse(gate.isConnecting)
        XCTAssertNil(gate.pendingTrigger)
    }
}
