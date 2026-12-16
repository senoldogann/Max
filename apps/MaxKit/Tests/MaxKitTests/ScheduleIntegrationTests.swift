import Foundation
import XCTest
@testable import MaxKit

/// Schedule create, patch and delete against a real maxd. Skipped unless
/// both `MAX_INTEGRATION_URL` and `MAX_INTEGRATION_TOKEN` are set, so CI
/// without a running engine stays green.
final class ScheduleIntegrationTests: XCTestCase {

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

    func testScheduleCreatePatchDeleteAgainstRealMaxd() async throws {
        let client = try makeClient()

        let prompt = "MaxKit integration schedule \(UUID().uuidString)"
        let created = try await client.createSchedule(
            ScheduleSpec(
                goalID: nil, prompt: prompt, kind: .cron, cron: "0 9 * * 1-5",
                runAt: nil, timezone: "Europe/Helsinki", needsDesktop: false,
                approvalMode: .askRisky, provider: .claudeSubscription,
                enabled: true
            ),
            proof: nil, intent: UUID()
        )
        // Removes the schedule when an assertion stops the test before its
        // own delete.
        addTeardownBlock { [client] in
            if try await client.listSchedules().contains(where: { $0.id == created.id }) {
                try await client.deleteSchedule(id: created.id)
            }
        }
        XCTAssertEqual(created.prompt, prompt)
        XCTAssertEqual(created.kind, .cron)
        XCTAssertEqual(created.cron, "0 9 * * 1-5")
        XCTAssertTrue(created.enabled)
        XCTAssertFalse(created.id.isEmpty)

        let patched = try await client.updateSchedule(
            id: created.id,
            SchedulePatch(
                goalID: nil, prompt: nil, kind: nil, cron: nil, runAt: nil,
                timezone: nil, needsDesktop: nil, approvalMode: nil,
                provider: nil, enabled: false
            )
        )
        XCTAssertEqual(patched.id, created.id)
        XCTAssertFalse(patched.enabled)
        XCTAssertEqual(patched.prompt, prompt)

        try await client.deleteSchedule(id: created.id)
        let afterDelete = try await client.listSchedules()
        XCTAssertFalse(afterDelete.contains { $0.id == created.id })
    }
}
