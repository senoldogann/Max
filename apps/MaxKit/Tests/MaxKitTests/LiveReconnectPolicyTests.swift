import Foundation
import XCTest
@testable import MaxKit

/// The live view's reconnect backoff and retry decision are pure, so
/// they are unit tests: a dropped socket is retried, a refusal is not.
final class LiveReconnectPolicyTests: XCTestCase {

    func testDelayDoublesFromOneSecondToTheThirtySecondCap() {
        let policy = LiveReconnectPolicy()
        XCTAssertEqual(policy.delay(forAttempt: 1), .seconds(1))
        XCTAssertEqual(policy.delay(forAttempt: 2), .seconds(2))
        XCTAssertEqual(policy.delay(forAttempt: 3), .seconds(4))
        XCTAssertEqual(policy.delay(forAttempt: 4), .seconds(8))
        XCTAssertEqual(policy.delay(forAttempt: 5), .seconds(16))
        XCTAssertEqual(policy.delay(forAttempt: 6), .seconds(30))
        XCTAssertEqual(policy.delay(forAttempt: 10), .seconds(30))
    }

    func testDelayHonorsACustomPolicy() {
        let policy = LiveReconnectPolicy(
            initialDelay: .seconds(2), maximumDelay: .seconds(5), multiplier: 3
        )
        XCTAssertEqual(policy.delay(forAttempt: 1), .seconds(2))
        XCTAssertEqual(policy.delay(forAttempt: 2), .seconds(5))
        XCTAssertEqual(policy.delay(forAttempt: 3), .seconds(5))
    }

    func testADroppedSocketIsRetried() {
        XCTAssertTrue(LiveReconnectPolicy().shouldRetry(error: LiveClientError.closed(code: 1006)))
        XCTAssertTrue(LiveReconnectPolicy().shouldRetry(error: LiveClientError.closed(code: 1011)))
        XCTAssertTrue(
            LiveReconnectPolicy().shouldRetry(error: URLError(.cannotConnectToHost))
        )
        XCTAssertTrue(LiveReconnectPolicy().shouldRetry(error: URLError(.timedOut)))
    }

    func testARefusalIsNeverRetried() {
        let policy = LiveReconnectPolicy()
        XCTAssertFalse(policy.shouldRetry(error: LiveClientError.unauthorized))
        XCTAssertFalse(
            policy.shouldRetry(error: MaxClientError.updateNeeded(body: "update the app"))
        )
        XCTAssertFalse(
            policy.shouldRetry(
                error: LiveClientError.codedError(code: "screen_recording_required", message: "allow it")
            )
        )
        XCTAssertFalse(policy.shouldRetry(error: LiveClientError.serverError("boom")))
        XCTAssertFalse(policy.shouldRetry(error: LiveClientError.invalidMessage("x")))
    }

    func testCancellationIsNeverRetried() {
        XCTAssertFalse(LiveReconnectPolicy().shouldRetry(error: CancellationError()))
    }
}
