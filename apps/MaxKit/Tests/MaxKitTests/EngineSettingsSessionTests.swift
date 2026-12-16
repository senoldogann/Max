import Foundation
import XCTest
@testable import MaxKit

/// Settings → Engine against a stand-in engine: reading, editing, saving,
/// the running-task question and the wait for the restart.
@MainActor
final class EngineSettingsSessionTests: XCTestCase {

    private static func snapshot(port: Int) -> EngineSettingsSnapshot {
        EngineSettingsSnapshot(
            values: [
                "provider": .text("claude-subscription"),
                "opencode_go_model": .text(""),
                "public_url": .text(""),
                "tailnet_port": .number(port),
            ]
        )
    }

    private static let saved = EngineSettingsSaved(
        restartFollows: true, path: "/tmp/settings.json"
    )

    func testLoadShowsTheEnginesValues() async {
        let engine = StandInEngine(reads: [.success(Self.snapshot(port: 9000))])
        let session = EngineSettingsSession(api: engine)
        await session.load()

        XCTAssertEqual(session.phase, .ready)
        XCTAssertEqual(session.draft.tailnetPortText, "9000")
        XCTAssertFalse(session.hasChanges)
    }

    func testALaterReadKeepsAnEditUnderWay() async {
        let engine = StandInEngine(reads: [
            .success(Self.snapshot(port: 9000)), .success(Self.snapshot(port: 9000)),
        ])
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"
        await session.load()

        XCTAssertEqual(session.draft.tailnetPortText, "9100")
        XCTAssertTrue(session.hasChanges)
    }

    func testAFailedFirstReadSaysWhy() async {
        let engine = StandInEngine(reads: [.failure(URLError(.cannotConnectToHost))])
        let session = EngineSettingsSession(api: engine)
        await session.load()

        XCTAssertNil(session.snapshot)
        XCTAssertNotNil(session.loadError)
    }

    func testARunningTaskAsksThenSavesWhenTheOwnerAgrees() async {
        let engine = StandInEngine(
            reads: [.success(Self.snapshot(port: 9000))],
            saves: [
                .failure(MaxClientError.http(statusCode: 409, body: "A run is active.")),
                .success(Self.saved),
            ]
        )
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"

        await session.save()
        XCTAssertEqual(session.failure, .runActive)
        XCTAssertEqual(session.phase, .ready)

        await session.saveStoppingRun()
        XCTAssertNil(session.failure)
        XCTAssertEqual(session.phase, .restarting)
        let sent = await engine.sent
        XCTAssertEqual(sent.map(\.restartNow), [false, true])
        XCTAssertEqual(sent.map(\.tailnetPort), [9100, 9100])
    }

    func testRefusedValuesAreShownWithTheirReasons() async {
        let body = #"{"detail":{"problems":[{"setting":"tailnet_port","reason":"reserved"}]}}"#
        let engine = StandInEngine(
            reads: [.success(Self.snapshot(port: 9000))],
            saves: [.failure(MaxClientError.http(statusCode: 422, body: body))]
        )
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"
        await session.save()

        XCTAssertEqual(
            session.failure,
            .rejected([EngineSettingsRejection(setting: "tailnet_port", reason: "reserved")])
        )
    }

    func testNothingIsSentWhenNothingChanged() async {
        let engine = StandInEngine(reads: [.success(Self.snapshot(port: 9000))], saves: [])
        let session = EngineSettingsSession(api: engine)
        await session.load()
        await session.save()

        let sent = await engine.sent
        XCTAssertTrue(sent.isEmpty)
        XCTAssertEqual(session.phase, .ready)
    }

    func testTheRestartFinishesWhenTheEngineIsBackWithTheNewValue() async {
        let engine = StandInEngine(
            reads: [
                .success(Self.snapshot(port: 9000)),
                // Still the old engine for a moment, then down, then back.
                .success(Self.snapshot(port: 9000)),
                .failure(URLError(.cannotConnectToHost)),
                .success(Self.snapshot(port: 9100)),
            ],
            saves: [.success(Self.saved)]
        )
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"
        await session.save()
        await session.awaitRestart(attempts: 5, pause: .zero)

        XCTAssertEqual(session.phase, .ready)
        XCTAssertTrue(session.restartFinished)
        XCTAssertFalse(session.restartFailed)
        XCTAssertEqual(session.snapshot?.integer(.tailnetPort), 9100)
        XCTAssertFalse(session.hasChanges)
    }

    /// Task 789: an answer from before the engine stopped, followed by
    /// failed reads, is not a finished restart.
    func testAnOldReadThenFailuresIsNotAFinishedRestart() async {
        let engine = StandInEngine(
            reads: [
                .success(Self.snapshot(port: 9000)),
                // Still the old engine for a moment, then down for good.
                .success(Self.snapshot(port: 9000)),
                .failure(URLError(.cannotConnectToHost)),
            ],
            saves: [.success(Self.saved)]
        )
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"
        await session.save()
        await session.awaitRestart(attempts: 4, pause: .zero)

        XCTAssertTrue(session.restartFailed)
        XCTAssertFalse(session.restartFinished)
        XCTAssertFalse(session.restartUnconfirmed)
        XCTAssertEqual(session.snapshot?.integer(.tailnetPort), 9000)
        XCTAssertEqual(session.phase, .ready)
    }

    /// Task 789: an engine that keeps answering with other values (an
    /// environment variable may win) is unconfirmed, not restarted.
    func testAnEngineAnsweringWithOtherValuesIsUnconfirmed() async {
        let engine = StandInEngine(
            reads: [.success(Self.snapshot(port: 9000))],
            saves: [.success(Self.saved)]
        )
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"
        await session.save()
        await session.awaitRestart(attempts: 3, pause: .zero)

        XCTAssertTrue(session.restartUnconfirmed)
        XCTAssertFalse(session.restartFinished)
        XCTAssertFalse(session.restartFailed)
        XCTAssertEqual(session.snapshot?.integer(.tailnetPort), 9000)
        XCTAssertTrue(session.hasChanges)
        XCTAssertEqual(session.phase, .ready)
    }

    func testAnEngineThatNeverComesBackIsReported() async {
        let engine = StandInEngine(
            reads: [.success(Self.snapshot(port: 9000)), .failure(URLError(.cannotConnectToHost))],
            saves: [.success(Self.saved)]
        )
        let session = EngineSettingsSession(api: engine)
        await session.load()
        session.draft.tailnetPortText = "9100"
        await session.save()
        await session.awaitRestart(attempts: 3, pause: .zero)

        XCTAssertTrue(session.restartFailed)
        XCTAssertFalse(session.restartFinished)
        XCTAssertEqual(session.phase, .ready)
    }
}

/// A stand-in engine: answers reads in order (the last answer repeats) and
/// saves in order, and remembers every save it was sent.
private actor StandInEngine: EngineSettingsAPI {
    private var reads: [Result<EngineSettingsSnapshot, Error>]
    private var saves: [Result<EngineSettingsSaved, Error>]
    private(set) var sent: [EngineSettingsRequest] = []

    init(
        reads: [Result<EngineSettingsSnapshot, Error>],
        saves: [Result<EngineSettingsSaved, Error>] = []
    ) {
        self.reads = reads
        self.saves = saves
    }

    func engineSettings() async throws -> EngineSettingsSnapshot {
        let next = reads.count > 1 ? reads.removeFirst() : reads[0]
        return try next.get()
    }

    func saveEngineSettings(_ request: EngineSettingsRequest) async throws -> EngineSettingsSaved {
        sent.append(request)
        return try saves.removeFirst().get()
    }
}
