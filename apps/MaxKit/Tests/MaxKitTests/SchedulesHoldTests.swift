import Foundation
import XCTest
@testable import MaxKit

/// The Schedules screen's pause-all switch rides along with the list: an
/// engine before the hold route answers 404, which hides the switch and
/// leaves the rows alone; a working hold shows what the engine stored and
/// writes a change back.
@MainActor
final class SchedulesHoldTests: XCTestCase {

    /// An engine without the hold route (the build installed before the
    /// switch shipped): the rows still show and the screen shows no error.
    func testAnEngineWithoutTheHoldRouteHidesTheSwitchWithoutAnError() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[]")
        try await answer(
            requests, "GET /v1/schedules/hold", status: 404, body: #"{"detail":"Not Found"}"#
        )
        await load.value

        XCTAssertNil(session.holdPaused)
        XCTAssertNil(session.failure)
        XCTAssertFalse(session.isLoading)
    }

    /// A hold the engine stores shows as a paused switch, and flipping it
    /// back sends the PUT and takes the engine's answer.
    func testTheHoldReadsAndWritesTheSwitch() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[]")
        try await answer(requests, "GET /v1/schedules/hold", body: Self.holdJSON(paused: true))
        await load.value
        XCTAssertEqual(session.holdPaused, true)

        let change = Task { await session.setHoldPaused(false) }
        try await answer(requests, "PUT /v1/schedules/hold", body: Self.holdJSON(paused: false))
        await change.value

        XCTAssertEqual(session.holdPaused, false)
        XCTAssertFalse(session.isHoldChanging)
        XCTAssertNil(session.failure)
    }

    /// A hold that fails for any other reason is the screen's failure: the
    /// switch stays hidden rather than showing a state nobody knows.
    func testAFailedHoldLandsInTheFailure() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let session = SchedulesSession(client: client)

        let load = Task { await session.load() }
        try await answer(requests, "GET /v1/schedules", body: "[]")
        try await answer(
            requests, "GET /v1/schedules/hold", status: 500,
            body: #"{"detail":"store unavailable"}"#
        )
        await load.value

        XCTAssertNil(session.holdPaused)
        XCTAssertNotNil(session.failure)
    }

    /// Answers the next request with this key, failing the test when the
    /// client never sent it.
    private func answer(
        _ requests: HeldRequests, _ key: String, status: Int = 200, body: String
    ) async throws {
        guard let request = await requests.next(key) else {
            XCTFail("no \(key) arrived")
            throw HoldTestFailure.missingRequest
        }
        request.answer(status: status, body: body)
    }

    private enum HoldTestFailure: Error {
        case missingRequest
    }

    private static func holdJSON(paused: Bool) -> String {
        """
        {"paused":\(paused),"updated_at":"2026-12-13T09:00:00Z"}
        """
    }
}
