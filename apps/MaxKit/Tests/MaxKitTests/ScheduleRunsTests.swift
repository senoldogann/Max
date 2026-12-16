import Foundation
import XCTest
@testable import MaxKit

/// A schedule's Run now and run history (task 541): the two models decode
/// the engine's answers, the status words stay friendly, and the session
/// sends both routes only when the version features list
/// `schedule_run_now`.
@MainActor
final class ScheduleRunsTests: XCTestCase {

    private static let scheduleJSON = """
        {"id":"s1","goal_id":null,"prompt":"Morning summary","kind":"cron",
         "cron":"30 8 * * *","run_at":null,"timezone":"Europe/Helsinki",
         "needs_desktop":false,"approval_mode":"ask_risky",
         "provider":"claude-subscription","enabled":true,"last_slot":null,
         "created_at":"2026-12-10T03:30:15Z"}
        """

    private static let versionWithRunNow = """
        {"api_version":3,"engine_version":"0.1.0","chat_queue":true,
         "features":["schedule_run_now"]}
        """

    private static let versionWithoutRunNow = """
        {"api_version":3,"engine_version":"0.1.0","chat_queue":true,
         "features":["message_edit"]}
        """

    func testRunStartDecodesStartedAndQueued() throws {
        let started = try JSONDecoder().decode(
            ScheduleRunStart.self,
            from: Data(
                #"{"run_id":"r1","conversation_id":"c1","schedule_id":"s1","state":"started"}"#.utf8
            )
        )
        XCTAssertEqual(started.runID, "r1")
        XCTAssertEqual(started.conversationID, "c1")
        XCTAssertEqual(started.scheduleID, "s1")
        XCTAssertEqual(started.state, "started")

        let queued = try JSONDecoder().decode(
            ScheduleRunStart.self,
            from: Data(
                #"{"run_id":null,"conversation_id":null,"schedule_id":"s1","state":"queued"}"#.utf8
            )
        )
        XCTAssertNil(queued.runID)
        XCTAssertNil(queued.conversationID)
        XCTAssertEqual(queued.state, "queued")
    }

    func testRunHistoryDecodesAndWordsKnownAndUnknownStatuses() throws {
        let runs = try JSONDecoder().decode(
            [ScheduleRun].self,
            from: Data(
                #"[{"id":"r2","status":"done","created_at":"2026-01-01T00:00:00+00:00","finished_at":"2026-01-01T00:01:00+00:00"},{"id":"r1","status":"error","created_at":"2026-01-01T00:00:00+00:00","finished_at":null}]"#.utf8
            )
        )
        XCTAssertEqual(runs.map(\.id), ["r2", "r1"])
        XCTAssertEqual(runs[0].finishedAt, "2026-01-01T00:01:00+00:00")
        XCTAssertNil(runs[1].finishedAt)
        XCTAssertEqual(
            scheduleRunStatusText(runs[1], locale: Locale(identifier: "tr")), "Tamamlanmadı"
        )
        XCTAssertEqual(
            scheduleRunStatusText(runs[1], locale: Locale(identifier: "en")), "Didn’t finish"
        )
        let future = ScheduleRun(
            id: "r3", status: "throttled", createdAt: "2026-01-01T00:00:00+00:00", finishedAt: nil
        )
        XCTAssertEqual(scheduleRunStatusText(future), "throttled")
    }

    func testRunNowStartsAndQueuesWithTheFeature() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)
        try await load(session, requests, version: Self.versionWithRunNow)
        let schedule = try XCTUnwrap(session.schedules.first)

        let start = Task { await session.runNow(schedule) }
        try await answer(
            requests, "POST /v1/schedules/s1/run",
            body: #"{"run_id":"r1","conversation_id":"c1","schedule_id":"s1","state":"started"}"#
        )
        await start.value
        XCTAssertNil(session.runNowFailure)
        XCTAssertNotNil(session.runNowNotice)
        XCTAssertFalse(session.isRunningNow)

        let queued = Task { await session.runNow(schedule) }
        try await answer(
            requests, "POST /v1/schedules/s1/run",
            body: #"{"run_id":null,"conversation_id":null,"schedule_id":"s1","state":"queued"}"#
        )
        await queued.value
        XCTAssertNil(session.runNowFailure)
        XCTAssertNotNil(session.runNowNotice)
    }

    func testRunHistoryReadsTheFeatureRoute() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)
        try await load(session, requests, version: Self.versionWithRunNow)
        let schedule = try XCTUnwrap(session.schedules.first)

        let history = Task { try await session.runs(schedule) }
        try await answer(
            requests, "GET /v1/schedules/s1/runs",
            body: #"[{"id":"r1","status":"done","created_at":"2026-01-01T00:00:00+00:00","finished_at":null}]"#
        )
        let runs = try await history.value
        XCTAssertEqual(runs.map(\.status), ["done"])
    }

    /// An older engine gets neither request: Run now does nothing and the
    /// history stays empty instead of probing a route that would 404.
    func testAnEngineWithoutTheFeatureSendsNothing() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)
        try await load(session, requests, version: Self.versionWithoutRunNow)
        let schedule = try XCTUnwrap(session.schedules.first)

        await session.runNow(schedule)
        XCTAssertNil(session.runNowNotice)
        XCTAssertNil(session.runNowFailure)
        let runs = try await session.runs(schedule)
        XCTAssertEqual(runs, [])
        XCTAssertFalse(requests.hasArrived("POST /v1/schedules/s1/run"))
        XCTAssertFalse(requests.hasArrived("GET /v1/schedules/s1/runs"))
    }

    private func load(
        _ session: SchedulesSession, _ requests: HeldRequests, version: String
    ) async throws {
        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[\(Self.scheduleJSON)]")
        try await answer(requests, "GET /v1/version", body: version)
        await load.value
        XCTAssertNil(session.failure)
    }

    private func answer(
        _ requests: HeldRequests, _ key: String, status: Int = 200, body: String
    ) async throws {
        guard let request = await requests.next(key) else {
            XCTFail("no \(key) arrived")
            throw RunTestFailure.missingRequest
        }
        request.answer(status: status, body: body)
    }

    private enum RunTestFailure: Error {
        case missingRequest
    }
}
