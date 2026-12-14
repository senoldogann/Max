import XCTest

/// iOS recover flow (task 116) against a real local maxd with
/// `apps/uitests/fixtures/chat-reply.json`: the same kill and restart as
/// the Mac recover test, on the Simulator. The iOS watch polls only in
/// the foreground, so the test never backgrounds the app; XCUITest keeps
/// it foregrounded throughout.
///
/// Guarded by phase: this runs only with `MAX_E2E_OFFLINE_RECOVER=1`,
/// in its own phase in run-ui-tests.sh, which kills maxd on the first
/// signal and restarts it on the second through `run_two_signal_test`.
/// The test signals over HTTP to the script's listener on 127.0.0.1:8772:
/// the test runner is a host process like the Mac one, so the loopback
/// address reaches the listener; only the app under test runs in the
/// Simulator. The failure path -- maxd stays down -- is already covered
/// by testOfflineLiveNoticesKilledMaxd (task 111, Mac) and is not
/// duplicated here. In the shared chat phase this test skips. See
/// `apps/uitests/README.md`.
final class MaxIOSRecoverUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Recover: one turn, a draft, kill, the not-reachable line with
    /// the composer still writable, the draft sent offline and waiting
    /// to go out, restart, and within 10 s the line is gone and the
    /// queued message has gone out. The flow lives in `RecoverFlow`.
    @MainActor
    func testOfflineLiveRecoversWhenMaxdRestarts() async throws {
        let dataDirectory = try requirePhase("MAX_E2E_OFFLINE_RECOVER")
        let app = E2EHarness.launch(dataDirectory: dataDirectory)
        try await RecoverFlow.run(app: app)
    }

    /// The data directory, or a skip when this phase is not the test's.
    @MainActor
    private func requirePhase(_ flag: String) throws -> String {
        let value = ProcessInfo.processInfo.environment[flag] ?? ""
        try XCTSkipUnless(value == "1", "\(flag) is not 1; not this test's phase.")
        return try E2EHarness.requireDataDirectory()
    }
}
