import XCTest
@testable import MaxKit

/// Task 435 (audit M85): the durable install state lives in several files;
/// the phase the installer acts on is derived from them in one place, with
/// the precedence the installer used to spell out as scattered checks.
final class EngineInstallPhaseTests: XCTestCase {
    private func snapshot(
        marker: EngineInstallMarker? = nil, installed: String? = "old", pending: Bool = false,
        executable: Bool = true, failed: String? = nil, refusal: EngineSchemaRefusal? = nil
    ) -> EngineInstallSnapshot {
        EngineInstallSnapshot(
            marker: marker, installedBuild: installed, treePending: pending,
            hasExecutable: executable, failedBuild: failed, schemaRefusal: refusal
        )
    }

    private func phase(
        _ snapshot: EngineInstallSnapshot, bundled: String = "new", retry: Bool = false
    ) -> EngineInstallPhase {
        engineInstallPhase(snapshot, bundledBuild: bundled, retry: retry)
    }

    func testACutOffRollbackIsFinishedBeforeAnythingElse() {
        // Even when the tree in place already matches the bundle: the marker
        // may be the only record that the database still has to go back.
        let rolling = EngineInstallMarker(build: "new", databaseVersion: 15)
            .beginningRollback(backup: "maxd-old.sqlite3")
        XCTAssertEqual(phase(snapshot(marker: rolling, installed: "new")), .rollingBack(rolling))
        XCTAssertEqual(
            phase(snapshot(marker: rolling, installed: nil, pending: true)), .rollingBack(rolling)
        )
    }

    func testALegacyCutOffRollbackIsStillFinished() {
        // Task 347: a marker without the rollback flag, the previous tree back
        // in place and a failed-build receipt naming the marker's build.
        let marker = EngineInstallMarker(build: "new", databaseVersion: 15)
        XCTAssertEqual(
            phase(snapshot(marker: marker, installed: "old", failed: "new")), .rollingBack(marker)
        )
    }

    func testASettledBundledTreeIsCurrent() {
        XCTAssertEqual(phase(snapshot(installed: "new")), .current(build: "new"))
        // A tree without a runnable maxd is not current, however fresh its receipt.
        XCTAssertEqual(
            phase(snapshot(installed: "new", executable: false)), .installNeeded(bundledBuild: "new")
        )
    }

    func testAFailedBuildIsNotRetriedUntilTheOwnerAsks() {
        XCTAssertEqual(phase(snapshot(failed: "new")), .previouslyFailed(build: "new"))
        XCTAssertEqual(phase(snapshot(failed: "new"), retry: true), .installNeeded(bundledBuild: "new"))
        // A pending tree is verified first; the failed receipt only gates a fresh install.
        XCTAssertEqual(
            phase(snapshot(installed: "new", pending: true, failed: "new")),
            .verifying(installedBuild: "new", markerApplies: false)
        )
    }

    func testAPendingTreeIsVerifiedWithItsMarkerWhenItMatches() {
        let marker = EngineInstallMarker(build: "new", databaseVersion: 15)
        XCTAssertEqual(
            phase(snapshot(marker: marker, installed: "new", pending: true)),
            .verifying(installedBuild: "new", markerApplies: true)
        )
        XCTAssertEqual(
            phase(snapshot(marker: marker, installed: "else", pending: true)),
            .verifying(installedBuild: "else", markerApplies: false)
        )
        XCTAssertEqual(
            phase(snapshot(installed: nil, pending: true)),
            .verifying(installedBuild: nil, markerApplies: false)
        )
    }

    func testARefusedBuildIsRecheckedBeforePreparingAgain() {
        let refusal = EngineSchemaRefusal(build: "new", schema: 14)
        XCTAssertEqual(phase(snapshot(refusal: refusal)), .schemaRefused(refusal))
        // A refusal for another build does not gate this bundle.
        let other = EngineSchemaRefusal(build: "else", schema: 14)
        XCTAssertEqual(phase(snapshot(refusal: other)), .installNeeded(bundledBuild: "new"))
    }

    func testAStaleMarkerDoesNotBlockAFreshInstall() {
        // The verdict was in and only removing the marker failed.
        let marker = EngineInstallMarker(build: "new", databaseVersion: 15)
        XCTAssertEqual(
            phase(snapshot(marker: marker, installed: "new")), .current(build: "new")
        )
        XCTAssertEqual(
            phase(snapshot(marker: marker, installed: "old")), .installNeeded(bundledBuild: "new")
        )
    }

    func testACutOffRollbackPrecedesTheFailedBuildGate() {
        // Found in the review of task 435: the rollback marker names the
        // bundled build, which also has a failed receipt; the rollback is
        // finished first, not skipped as an already-failed bundle.
        let rolling = EngineInstallMarker(build: "new", databaseVersion: 15)
            .beginningRollback(backup: "maxd-old.sqlite3")
        XCTAssertEqual(
            phase(snapshot(marker: rolling, installed: "old", failed: "new")), .rollingBack(rolling)
        )
    }

    func testTheFailedBuildGatePrecedesASchemaRefusal() {
        // Found in the review of task 435: both receipts name the bundle.
        // Without a retry the failed gate wins; a retry rechecks the schema.
        let refusal = EngineSchemaRefusal(build: "new", schema: 14)
        XCTAssertEqual(
            phase(snapshot(failed: "new", refusal: refusal)), .previouslyFailed(build: "new")
        )
        XCTAssertEqual(
            phase(snapshot(failed: "new", refusal: refusal), retry: true), .schemaRefused(refusal)
        )
    }
}
