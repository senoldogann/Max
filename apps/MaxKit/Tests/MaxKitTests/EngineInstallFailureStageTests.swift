import XCTest
@testable import MaxKit

/// Found in the review of task 435 (PR 603): the Mac app mapped every failed
/// rollback to the blocked-recovery stage, so a rollback that finished with
/// only the previous engine's health check failing, or one that left no
/// rolling-back marker, sent the owner to a recovery folder and a "retry
/// after repair" with nothing to repair.
final class EngineInstallFailureStageTests: XCTestCase {
    func testOnlyAResumableRollbackIsBlockedRecovery() {
        XCTAssertEqual(
            engineInstallFailureStage(.rollbackFailed(resumable: true), message: "m"),
            .recoveryBlocked("m")
        )
        XCTAssertEqual(
            engineInstallFailureStage(.rollbackFailed(resumable: false), message: "m"),
            .failed("m")
        )
    }

    func testRecoveryStoppedOnItsFilesIsBlockedRecovery() {
        XCTAssertEqual(
            engineInstallFailureStage(.recoveryStopped, message: "m"), .recoveryBlocked("m")
        )
    }

    func testAHealthyRollbackIsRestoredAndOtherFailuresArePlain() {
        XCTAssertEqual(engineInstallFailureStage(.restored, message: "m"), .restored("m"))
        XCTAssertEqual(engineInstallFailureStage(.failed, message: "m"), .failed("m"))
    }
}
