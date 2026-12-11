import XCTest
@testable import MaxKit

final class EngineReconnectTests: XCTestCase {
    func testHealthyRollbackReconnects() {
        XCTAssertTrue(shouldReconnectAfterEngineInstall(from: .starting, to: .restored("Restored")))
    }

    func testFailureWithoutRestoredEngineDoesNotReconnect() {
        XCTAssertFalse(shouldReconnectAfterEngineInstall(from: .starting, to: .failed("Failed")))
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
