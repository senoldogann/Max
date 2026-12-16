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
            connectionAttemptOutcome(for: MaxClientError.deviceTokenRejected),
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

    // MARK: - Reconnect machine

    /// The transition table both roots run (task 433).
    func testReconnectMachineTransitions() {
        typealias State = ReconnectMachineState<ReconnectTrigger>
        typealias Event = ReconnectMachineEvent<ReconnectTrigger>
        typealias Effect = ReconnectMachineEffect<ReconnectTrigger>
        let rejected = ReconnectTrigger.tokenRejected("rejected")
        let cases: [(State, Event, State, Effect)] = [
            (.idle, .request(.engineBack),
             .connecting(current: .engineBack, pending: nil), .run(.engineBack)),
            (.connecting(current: .engineBack, pending: nil), .request(rejected),
             .connecting(current: .engineBack, pending: rejected), .none),
            (.connecting(current: .engineBack, pending: rejected), .request(.engineBack),
             .connecting(current: .engineBack, pending: .engineBack), .none),
            (.connecting(current: .engineBack, pending: rejected), .finish(dropPending: false),
             .connecting(current: rejected, pending: nil), .run(rejected)),
            (.connecting(current: .engineBack, pending: rejected), .finish(dropPending: true),
             .idle, .none),
            (.connecting(current: .engineBack, pending: nil), .finish(dropPending: false),
             .idle, .none),
            (.connecting(current: .engineBack, pending: rejected), .cancelPending,
             .connecting(current: .engineBack, pending: nil), .none),
            (.idle, .finish(dropPending: false), .idle, .none),
            (.idle, .cancelPending, .idle, .none),
        ]
        for (state, event, expectedState, expectedEffect) in cases {
            let transition = reconnectMachineTransition(state: state, event: event)
            XCTAssertEqual(transition.state, expectedState, "\(state) + \(event)")
            XCTAssertEqual(transition.effect, expectedEffect, "\(state) + \(event)")
        }
    }

    /// Mac requests merge: recovery/spinner are sticky, erase clears.
    func testMacConnectRequestsMerge() {
        let plain = MacConnectRequest.connect(recoverOfflineChat: false, retry: false)
        let recoverRetry = MacConnectRequest.connect(recoverOfflineChat: true, retry: true)
        XCTAssertEqual(recoverRetry.merged(with: plain), recoverRetry)
        XCTAssertEqual(plain.merged(with: recoverRetry), recoverRetry)
        XCTAssertEqual(recoverRetry.merged(with: .afterErase), .afterErase)
        XCTAssertEqual(MacConnectRequest.afterErase.merged(with: recoverRetry), .afterErase)
    }

    func testReconnectMachineAppliesEventsInOrder() {
        var machine = ReconnectMachine<ReconnectTrigger>()
        XCTAssertEqual(machine.apply(.request(.engineBack)), .run(.engineBack))
        XCTAssertTrue(machine.isConnecting)
        XCTAssertEqual(machine.currentRequest, .engineBack)
        XCTAssertEqual(machine.apply(.request(.engineBack)), .none)
        XCTAssertEqual(machine.pendingRequest, .engineBack)
        XCTAssertEqual(machine.apply(.finish(dropPending: true)), .none)
        XCTAssertFalse(machine.isConnecting)
        XCTAssertNil(machine.currentRequest)
    }

    /// The iPhone adapter seam (task 433, M95): the attempt's last
    /// await is where the root can become unavailable or start leaving
    /// the pairing, so the ending is decided from state read after it
    /// and handed to `finish` with no await in between. Deciding
    /// before that await ran the queued trigger into a session the app
    /// had just given up on. This drives the machine the way
    /// `IOSRootView.runReconnects` does, flipping the root during the
    /// simulated last await.
    func testQueuedTriggerDropsWhenRootTurnsUnavailableDuringLastAwait() {
        for flip in ["unavailable", "leavingPairing", "neither"] {
            var machine = ReconnectMachine<ReconnectTrigger>()
            var isUnavailable = false
            var isLeavingPairing = false
            XCTAssertEqual(machine.apply(.request(.engineBack)), .run(.engineBack))
            // A second trigger queues behind the running attempt.
            XCTAssertEqual(machine.apply(.request(.tokenRejected("rejected"))), .none)
            // The attempt's last await (the drawer reload): the root
            // changes underneath it.
            if flip == "unavailable" { isUnavailable = true }
            if flip == "leavingPairing" { isLeavingPairing = true }
            let endedUnavailable = reconnectEndedUnavailable(
                isUnavailable: isUnavailable, isLeavingPairing: isLeavingPairing
            )
            let effect = machine.apply(.finish(dropPending: endedUnavailable))
            if flip == "neither" {
                XCTAssertEqual(effect, .run(.tokenRejected("rejected")), flip)
                XCTAssertTrue(machine.isConnecting, flip)
            } else {
                XCTAssertEqual(effect, .none, flip)
                XCTAssertFalse(machine.isConnecting, flip)
            }
        }
    }
}
