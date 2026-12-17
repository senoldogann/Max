import Foundation
import XCTest
@testable import MaxKit

/// The chat's connection and stop state as one value each (task 430,
/// state machine audit findings M4, N-A1-2 and M14).
@MainActor
final class ChatSessionConnectionTests: DeletedChatTestCase {

    func testPushPermissionNeedsACurrentAcceptedVersion() async throws {
        let (session, _) = try makeSession()
        XCTAssertFalse(session.pushAvailability.permitsPrompt)

        let positive = Task { await session.pollOnce() }
        try await held("GET /v1/version").answer(pushVersionJSON(true))
        await settle(positive, "the first valid capability arrived")
        XCTAssertEqual(session.pushAvailability, .verified(true))

        await session.applyConnectionSignal(.unreachable, error: nil, saveCache: false)
        XCTAssertFalse(session.pushAvailability.permitsPrompt)
        await session.applyConnectionSignal(.reachable, error: nil, saveCache: false)
        XCTAssertEqual(session.pushAvailability, .unverified)

        let old = Task { await session.pollOnce() }
        let heldOld = try await held("GET /v1/version")
        let newer = Task { await session.pollOnce() }
        try await held("GET /v1/version").answer(pushVersionJSON(false))
        await settle(newer, "the new notifier-off version arrived")
        heldOld.answer(pushVersionJSON(true))
        await settle(old, "the older notifier-on version arrived")
        XCTAssertEqual(session.pushAvailability, .verified(false))
        XCTAssertFalse(session.pushAvailability.permitsPrompt)

        let legacy = Task { await session.pollOnce() }
        try await held("GET /v1/version").answer(versionJSON)
        await settle(legacy, "the older engine actually answered")
        XCTAssertEqual(session.pushAvailability, .verified(nil))
        XCTAssertTrue(session.pushAvailability.permitsPrompt)
    }

    private func pushVersionJSON(_ running: Bool) -> String {
        String(versionJSON.dropLast()) + #","push_notifier_running":\#(running)}"#
    }

    /// Found by the state machine audit (M4): a start maxd answered with
    /// an error left `connectionState` live and `isConnected` false, and
    /// the watch's next reachable poll was no transition, so the chat
    /// stayed disconnected for as long as the session lived. The same
    /// sequence ends connected now that the flags derive from one value.
    func testAReachablePollAfterAFailedStartConnectsTheChat() async throws {
        let (session, _) = try makeSession()
        let starting = Task { _ = await session.start() }
        try await held("GET /v1/version").answer(versionJSON)
        try await held("GET /v1/conversations").answer(status: 500, body: #"{"detail":"boom"}"#)
        await settle(starting, "the start ended")
        XCTAssertEqual(session.connectionState, .live)
        XCTAssertFalse(session.isConnected)
        XCTAssertFalse(session.isReadOnly)

        await session.applyConnectionSignal(.reachable, error: nil, saveCache: true)

        assertLive(session)
    }

    /// A start that could not reach maxd and has no cache to show is
    /// lost but not read-only; the watch confirming the loss makes the
    /// chat read-only instead of leaving the two flags apart.
    func testTheWatchConfirmingALossMakesAChatWithoutCacheReadOnly() async throws {
        let (session, _) = try makeSession()
        let starting = Task { _ = await session.start() }
        try await held("GET /v1/version").fail(.notConnectedToInternet)
        try await held("GET /v1/conversations").fail(.notConnectedToInternet)
        await settle(starting, "the start ended")
        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertFalse(session.isConnected)
        XCTAssertFalse(session.isReadOnly)

        await session.applyConnectionSignal(
            .unreachable, error: URLError(.notConnectedToInternet), saveCache: true
        )

        XCTAssertEqual(session.connectionState, .lost)
        XCTAssertFalse(session.isConnected)
        XCTAssertTrue(session.isReadOnly)
    }

    /// Found by the state machine audit (M14): the stop in flight was a
    /// session-wide flag, so while A's stop was still being sent, the
    /// stop control of B's running reply sent nothing. The stop state
    /// names its run, so B's stop goes out beside A's.
    func testAStopInFlightForOneRunDoesNotBlockStoppingAnother() async throws {
        let (session, _) = try makeSession()
        _ = try await openRunning(session, "A", runID: "run-a")
        let stoppingA = Task { await session.stopCurrentRun() }
        let stopA = try await held("POST /v1/runs/run-a/stop")

        _ = try await openRunning(session, "B", runID: "run-b")
        let stoppingB = Task { await session.stopCurrentRun() }
        let stopB = try await held("POST /v1/runs/run-b/stop")

        stopA.answer("{}")
        stopB.answer("{}")
        await stoppingA.value
        await stoppingB.value
        XCTAssertFalse(session.isStoppingRun)
    }

    /// The lifecycle is one value: a shut-down session stays discarded
    /// and accepts no posts, whatever is asked of it afterwards.
    func testAShutDownSessionStaysDiscarded() async throws {
        let (session, _) = try makeSession()
        try await open(session, "A")

        await session.shutDown()
        session.startNewConversation()

        XCTAssertTrue(session.isDiscarded)
        XCTAssertFalse(session.acceptsPosts)
        XCTAssertNil(session.watchTask)
    }
}
