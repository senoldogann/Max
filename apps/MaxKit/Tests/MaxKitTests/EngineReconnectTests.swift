import XCTest
@testable import MaxKit

final class EngineReconnectTests: XCTestCase {
    func testHealthyRollbackReconnects() {
        XCTAssertTrue(shouldReconnectAfterEngineInstall(from: .starting, to: .restored("Restored")))
    }

    func testFailureWithoutRestoredEngineDoesNotReconnect() {
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .starting, to: .failed("Failed")))
    }

    /// Task 435: a blocked recovery is its own stage, carrying the way out
    /// (recovery folder, retry after repair); no engine came back, so no
    /// reconnect, and a plain failure never claims to be blocked.
    func testBlockedRecoveryDoesNotReconnectAndIsDistinctFromFailure() {
        let blocked = EngineInstallStage.recoveryBlocked("Blocked")
        XCTAssertTrue(blocked.isRecoveryBlocked)
        XCTAssertFalse(EngineInstallStage.failed("Failed").isRecoveryBlocked)
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .starting, to: blocked))
    }

    func testSuccessfulRetryAfterRollbackReconnects() {
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .restored("Restored"), to: .starting))
        XCTAssertTrue(shouldReconnectAfterEngineInstall(from: .starting, to: .ready))
    }

    func testRepeatedStateDoesNotReconnect() {
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .ready, to: .ready))
        let restored = EngineInstallStage.restored("Restored")
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: restored, to: restored))
    }

    func testEngineFoundCurrentAtLaunchDoesNotReconnect() {
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .idle, to: .ready))
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .idle, to: .development))
    }

    func testEngineStartedAfterApprovalReconnects() {
        XCTAssertTrue(shouldReconnectAfterEngineInstall(from: .awaitingApproval, to: .ready))
    }
}
