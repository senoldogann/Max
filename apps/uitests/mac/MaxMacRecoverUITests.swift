import XCTest

/// Mac recover flow (task 116) against a real local maxd with
/// `apps/uitests/fixtures/chat-reply.json`: the chat notices a killed
/// maxd and comes back live when the script restarts it on the same data
/// directory and port, in one xcodebuild invocation and one test.
///
/// Guarded by phase: this runs only with `MAX_E2E_OFFLINE_RECOVER=1`,
/// in its own phase in run-ui-tests.sh, which kills maxd on the first
/// signal and restarts it on the second through `run_two_signal_test`.
/// The failure path -- maxd stays down, the line stays, the composer
/// stays disabled -- is already covered by
/// testOfflineLiveNoticesKilledMaxd (task 111) and is not duplicated
/// here. In the shared chat phase this test skips. See
/// `apps/uitests/README.md`.
final class MaxMacRecoverUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Recover: one turn, an unsent draft, kill, the not-reachable line,
    /// restart, and within 10 s the line is gone, the composer is
    /// enabled, the draft is still there, and sending it round-trips
    /// against the restarted maxd. The flow lives in `RecoverFlow`.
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
