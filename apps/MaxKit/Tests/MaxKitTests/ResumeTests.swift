import Foundation
import XCTest
@testable import MaxKit

/// Resuming a cut-off run (task 346): the failure the engine marks
/// `can_resume`, the transcript the new run leaves, and the route the
/// session calls. Assertions are on state and identifiers, never words,
/// except the engine's own 409 reason, which is the point of that case.
@MainActor
final class ResumeDecodeTests: XCTestCase {

    private func message(failure: String) throws -> MessageOut {
        let json = """
            {"id":"\(String(repeating: "a", count: 32))","conversation_id":"A",\
            "role":"user","text":"do it","created_at":"2026-12-11T01:00:00Z",\
            "run_id":"run-old","run_state":"error","failure":\(failure)}
            """
        return try JSONDecoder().decode(MessageOut.self, from: Data(json.utf8))
    }

    func testACutOffFailureDecodesCanResume() throws {
        let stored = try message(
            failure: #"{"code":"interrupted","message":"cut off","can_resume":true}"#
        )

        XCTAssertEqual(stored.failure?.canResume, true)
        let mapped = try chatMessage(from: stored)
        XCTAssertTrue(mapped.canResumeRun)
        XCTAssertNotNil(mapped.failure)
    }

    func testAFailureWithoutTheKeyReadsAsNotResumable() throws {
        // An older engine sends no `can_resume` key at all.
        let stored = try message(failure: #"{"code":"interrupted","message":"cut off"}"#)

        XCTAssertEqual(stored.failure?.canResume, false)
        XCTAssertFalse(try chatMessage(from: stored).canResumeRun)
    }

    func testAnActivityRowDecodesCanResume() throws {
        let json = """
            {"id":"run-old","conversation_id":"A","kind":"chat","title":"do it",\
            "title_kind":"prompt","detail":"cut off","icon":"chat",\
            "time":"2026-12-11T01:00:00Z","approval_id":null,"state":"interrupted",\
            "approval_summary":null,"can_resume":true}
            """
        let item = try JSONDecoder().decode(ActivityItem.self, from: Data(json.utf8))

        XCTAssertTrue(item.canResume)
    }

    func testTheVersionFeatureIsTheEngineName() throws {
        let json = #"{"api_version":3,"engine_version":"0.1.0","features":["run_resume"]}"#
        let version = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))

        XCTAssertTrue(version.supports(.runResume))
    }
}

/// The transcript a resumed run leaves: the owner turn stays, its
/// failure goes, and the new run is followed under it.
@MainActor
final class ResumeTranscriptTests: XCTestCase {

    func testResumingKeepsTheTurnAndFollowsTheNewRun() {
        let ownerID = UUID()
        var owner = ChatMessage(
            id: ownerID, role: .owner, text: "do it", date: Date(), failure: "cut off"
        )
        owner.runID = "run-old"
        owner.failureSource = MessageFailureOut(
            code: .interrupted, message: "cut off", errorDetail: nil, canResume: true
        )
        var transcript = ChatTranscript.idle(messages: [owner])
        transcript.failure = "an older caption"

        let next = resuming(
            transcript, messageID: ownerID, runID: "run-new", runState: .running
        )

        XCTAssertEqual(next.messages.map(\.text), ["do it"])
        XCTAssertNil(next.messages.first?.failure)
        XCTAssertEqual(next.messages.first?.runID, "run-new")
        XCTAssertEqual(next.messages.first?.runState, .running)
        XCTAssertTrue(next.isRunning)
        XCTAssertEqual(next.runOwnerMessageID, ownerID)
        XCTAssertNil(next.failure)
    }

    func testAQueuedResumeWaitsInLineInsteadOfRunning() {
        let ownerID = UUID()
        let owner = ChatMessage(
            id: ownerID, role: .owner, text: "do it", date: Date(), failure: "cut off"
        )
        let transcript = ChatTranscript.idle(messages: [owner])

        let next = resuming(transcript, messageID: ownerID, runID: "run-new", runState: .queued)

        XCTAssertEqual(next.messages.first?.runState, .queued)
        XCTAssertFalse(next.isRunning)
        XCTAssertEqual(next.runOwnerMessageID, ownerID)
    }

    /// Found merging task 579 (watch Max live) with task 346 (resume):
    /// resuming reset the old run's browser picture but kept its desktop
    /// one, so the new run opened with the old run's Mac card and watch
    /// button before it touched the Mac.
    func testResumingClearsTheOldRunsLivePicture() {
        let ownerID = UUID()
        let owner = ChatMessage(
            id: ownerID, role: .owner, text: "do it", date: Date(), failure: "cut off"
        )
        var transcript = ChatTranscript.idle(messages: [owner])
        transcript.desktopUsedInRun = true
        transcript.lastLiveKind = .desktop

        let next = resuming(transcript, messageID: ownerID, runID: "run-new", runState: .running)

        XCTAssertFalse(next.desktopUsedInRun)
        XCTAssertNil(next.lastLiveKind)
        XCTAssertNil(liveWatchKind(for: next))
    }

    func testAnUnknownMessageLeavesTheTranscriptAlone() {
        let transcript = ChatTranscript.idle(messages: [
            ChatMessage(id: UUID(), role: .owner, text: "do it", date: Date(), failure: nil)
        ])

        XCTAssertEqual(
            resuming(transcript, messageID: UUID(), runID: "run-new", runState: .running),
            transcript
        )
    }

    func testOnlyA409CarriesTheEngineReason() {
        let refused = MaxClientError.http(
            statusCode: 409, body: #"{"detail":"This run cannot be resumed."}"#
        )
        XCTAssertEqual(resumeRefusalText(for: refused), "This run cannot be resumed.")
        XCTAssertNil(
            resumeRefusalText(
                for: MaxClientError.http(statusCode: 503, body: #"{"detail":"engine is stopping"}"#)
            )
        )
        XCTAssertNil(resumeRefusalText(for: URLError(.notConnectedToInternet)))
    }
}

/// The session's side: which route it calls, what a second tap does,
/// and what the chat shows when maxd refuses.
@MainActor
final class ResumeSessionTests: StaleLoadTestCase {

    private let ownerHex = String(repeating: "a", count: 32)

    private func cutOffJSON(canResume: Bool) -> String {
        """
        [{"id":"\(ownerHex)","conversation_id":"A","role":"user","text":"do it",\
        "created_at":"2026-12-11T01:00:00Z","run_id":"run-old","run_state":"error",\
        "failure":{"code":"interrupted","message":"cut off","can_resume":\(canResume)}}]
        """
    }

    /// Opens chat A on its cut-off turn, as an engine that lists
    /// `run_resume` answers; `features` names what it lists instead.
    private func openCutOff(
        _ session: ChatSession, canResume: Bool = true, features: [String] = ["run_resume"]
    ) async throws {
        let opening = Task { await session.open(conversationID: "A") }
        try await answerMode("A")
        try await held("GET /v1/conversations/A/messages").answer(cutOffJSON(canResume: canResume))
        await opening.value
        let listed = features.map { "\"\($0)\"" }.joined(separator: ",")
        session.engineInfo = try JSONDecoder().decode(
            VersionOut.self,
            from: Data(
                #"{"api_version":3,"engine_version":"0.1.0","features":[\#(listed)]}"#.utf8
            )
        )
    }

    func testResumingPostsTheRouteAndFollowsTheNewRun() async throws {
        let (session, _) = try makeSession()
        try await openCutOff(session)
        let ownerID = try uuid(fromHex: ownerHex)
        XCTAssertTrue(session.canResume(try XCTUnwrap(session.transcript.messages.first)))

        let resuming = Task { await session.resumeRun(messageID: ownerID) }
        let request = try await held("POST /v1/runs/run-old/resume")
        XCTAssertEqual(request.bodyText, "")
        request.answer(status: 201, body: #"{"run_id":"run-new","run_state":"running"}"#)
        await resuming.value

        XCTAssertEqual(session.transcript.messages.map(\.text), ["do it"])
        XCTAssertNil(session.transcript.messages.first?.failure)
        XCTAssertEqual(session.transcript.messages.first?.runID, "run-new")
        XCTAssertTrue(session.transcript.isRunning)
        XCTAssertNil(session.resumingMessageID)

        let events = try await held("GET /v1/runs/run-new/events")
        events.openStream()
        events.send(
            HeldEngine.eventFrame(id: 1, json: #"{"type":"text_delta","text":"done it"}"#)
        )
        events.send(HeldEngine.eventFrame(id: 2, json: #"{"type":"done"}"#))
        await until("the resumed reply shows") {
            session.transcript.messages.last?.text == "done it"
        }
        // The end of the run refetches the chat; answer it so nothing waits.
        try await held("GET /v1/conversations/A/messages").answer(cutOffJSON(canResume: false))
    }

    func testASecondTapWhileOneResumeIsInFlightSendsNoSecondCall() async throws {
        let (session, _) = try makeSession()
        try await openCutOff(session)
        let ownerID = try uuid(fromHex: ownerHex)

        let first = Task { await session.resumeRun(messageID: ownerID) }
        let request = try await held("POST /v1/runs/run-old/resume")
        XCTAssertEqual(session.resumingMessageID, ownerID)
        await session.resumeRun(messageID: ownerID)
        XCTAssertFalse(requests.hasArrived("POST /v1/runs/run-old/resume"))

        request.answer(status: 201, body: #"{"run_id":"run-new","run_state":"queued"}"#)
        await first.value
        XCTAssertEqual(session.transcript.messages.first?.runState, .queued)
        XCTAssertNil(session.resumingMessageID)
    }

    func testA409ShowsTheEngineReasonAndKeepsTheFailure() async throws {
        let (session, _) = try makeSession()
        try await openCutOff(session)
        let ownerID = try uuid(fromHex: ownerHex)

        let resuming = Task { await session.resumeRun(messageID: ownerID) }
        try await held("POST /v1/runs/run-old/resume").answer(
            status: 409, body: #"{"detail":"This run cannot be resumed."}"#
        )
        await resuming.value

        XCTAssertEqual(session.transcript.failure, "This run cannot be resumed.")
        XCTAssertNotNil(session.transcript.messages.first?.failure)
        XCTAssertFalse(session.transcript.isRunning)
        XCTAssertNil(session.resumingMessageID)
    }

    func testNoButtonWithoutCanResumeOrTheFeatureOrWhileReadOnly() async throws {
        let (session, _) = try makeSession()
        try await openCutOff(session, canResume: false)
        let message = try XCTUnwrap(session.transcript.messages.first)
        XCTAssertFalse(session.canResume(message))

        let (unlisted, _) = try makeSession()
        try await openCutOff(unlisted, features: ["message_edit"])
        let unlistedMessage = try XCTUnwrap(unlisted.transcript.messages.first)
        XCTAssertFalse(unlisted.canResume(unlistedMessage))
        // And the call itself sends nothing against such an engine.
        await unlisted.resumeRun(messageID: unlistedMessage.id)
        XCTAssertFalse(requests.hasArrived("POST /v1/runs/run-old/resume"))

        let (offline, _) = try makeSession()
        try await openCutOff(offline)
        await loseConnection(offline)
        let offlineMessage = try XCTUnwrap(offline.transcript.messages.first)
        XCTAssertTrue(offline.isReadOnly)
        XCTAssertFalse(offline.canResume(offlineMessage))
    }

    func testTheClientSendsNothingWithoutTheCapability() async throws {
        let (session, _) = try makeSession()
        let engine = try JSONDecoder().decode(
            VersionOut.self,
            from: Data(#"{"api_version":3,"engine_version":"0.1.0","features":[]}"#.utf8)
        )

        do {
            _ = try await session.client.resumeRun(id: "run-old", engine: engine)
            XCTFail("resumed without the capability")
        } catch let missing as EngineCapabilityMissing {
            XCTAssertEqual(missing.capability, "run_resume")
        }
        XCTAssertFalse(requests.hasArrived("POST /v1/runs/run-old/resume"))
    }
}
