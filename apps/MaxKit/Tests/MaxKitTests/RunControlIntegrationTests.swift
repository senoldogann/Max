import Foundation
import XCTest
@testable import MaxKit

/// The run control read against a real maxd. Skipped unless both
/// `MAX_INTEGRATION_URL` and `MAX_INTEGRATION_TOKEN` are set, so CI without
/// a running engine stays green. Stopping a run is exercised by the lead on the
/// Mac, where a run is easy to start and watch.
final class RunControlIntegrationTests: XCTestCase {

    private func makeClient() throws -> MaxClient {
        guard let urlString = ProcessInfo.processInfo.environment["MAX_INTEGRATION_URL"],
            let url = URL(string: urlString),
            let token = ProcessInfo.processInfo.environment["MAX_INTEGRATION_TOKEN"],
            !token.isEmpty
        else {
            throw XCTSkip("set MAX_INTEGRATION_URL and MAX_INTEGRATION_TOKEN to run")
        }
        return MaxClient(
            baseURL: url, deviceToken: token, session: .shared,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    func testListActiveRunsAgainstRealMaxd() async throws {
        let client = try makeClient()
        let runs = try await client.listActiveRuns()
        for run in runs {
            XCTAssertFalse(run.id.isEmpty)
            XCTAssertFalse(run.conversationID.isEmpty)
            XCTAssertFalse(run.createdAt.isEmpty)
        }
    }
}
