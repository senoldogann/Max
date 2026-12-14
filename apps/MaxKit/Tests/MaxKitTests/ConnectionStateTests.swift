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

    /// An engine that changed API version mid-session lands in the same
    /// update-needed state the version gate shows, from any state, naming
    /// the side to update; a reachable engine of this build's version is
    /// the way back.
    func testUpdateNeededSignalFromEveryState() {
        for state: ChatConnectionState in [.live, .lost, .staleToken] {
            XCTAssertEqual(
                resolveConnectionTransition(state: state, signal: .updateNeeded(.app)),
                .updateNeeded(.app)
            )
            XCTAssertEqual(
                resolveConnectionTransition(state: state, signal: .updateNeeded(.mac)),
                .updateNeeded(.mac)
            )
        }
        XCTAssertEqual(
            resolveConnectionTransition(state: .updateNeeded(.app), signal: .reachable),
            .live
        )
        XCTAssertEqual(
            resolveConnectionTransition(state: .updateNeeded(.app), signal: .unreachable),
            .lost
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

    /// A 426 is the update-needed state, never an HTTP error to retry,
    /// and its body names the side: an old engine asks for a Mac update
    /// (task 390, found by the task 365 design review).
    func testUpdateNeededAttemptIsUnavailableUpdateNeeded() {
        XCTAssertEqual(
            resolveConnectionAttempt(outcome: .updateNeeded(.app)),
            .unavailableUpdateNeeded(.app)
        )
        XCTAssertEqual(
            resolveConnectionAttempt(outcome: .updateNeeded(.mac)),
            .unavailableUpdateNeeded(.mac)
        )
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.updateNeeded(body: "")),
            .updateNeeded(.app)
        )
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.http(statusCode: 426, body: "")),
            .updateNeeded(.app)
        )
        let oldEngine = #"{"detail":{"code":"api_version_mismatch","error":"too old","api_version":2}}"#
        XCTAssertEqual(
            connectionAttemptOutcome(for: MaxClientError.updateNeeded(body: oldEngine)),
            .updateNeeded(.mac)
        )
        XCTAssertEqual(
            connectionAttemptOutcome(
                for: MaxClientError.http(statusCode: 426, body: oldEngine)
            ),
            .updateNeeded(.mac)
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
