import Foundation
import XCTest
@testable import MaxKit

/// `RunEvent` decoding against the exact wire shapes the engine publishes.
final class RunEventTests: XCTestCase {

    private func decode(_ json: String) throws -> RunEvent {
        try JSONDecoder().decode(RunEvent.self, from: Data(json.utf8))
    }

    func testTextDelta() throws {
        let event = try decode(#"{"type":"text_delta","text":"Hello"}"#)
        XCTAssertEqual(event, .textDelta("Hello"))
    }

    func testToolCallWithArguments() throws {
        let event = try decode(
            #"{"type":"tool_call","id":"call_1","name":"browser_act","arguments_json":"{\"steps\":[]}"}"#
        )
        XCTAssertEqual(event, .toolCall(id: "call_1", name: "browser_act", argumentsJSON: "{\"steps\":[]}"))
    }

    func testToolCallWithoutArguments() throws {
        let event = try decode(#"{"type":"tool_call","id":"call_2","name":"noop","arguments_json":null}"#)
        XCTAssertEqual(event, .toolCall(id: "call_2", name: "noop", argumentsJSON: nil))
    }

    func testUsageWithBothCounts() throws {
        let event = try decode(#"{"type":"usage","input_tokens":120,"output_tokens":45}"#)
        XCTAssertEqual(event, .usage(inputTokens: 120, outputTokens: 45))
    }

    func testUsageWithUnknownCounts() throws {
        let event = try decode(#"{"type":"usage","input_tokens":null,"output_tokens":null}"#)
        XCTAssertEqual(event, .usage(inputTokens: nil, outputTokens: nil))
    }

    func testToolStep() throws {
        let event = try decode(
            #"{"type":"tool_step","call_id":"call-1","agent":0,"depth":0,"kind":"page_open","tool":"browser_navigate","target":"example.com","outcome":"denied","reason":"owner_denied","counts":{"files":2},"started_at":"2026-12-14T00:00:00+00:00","duration_ms":12}"#
        )
        guard case .toolStep(let step) = event else {
            XCTFail("expected a tool step, got \(event)")
            return
        }
        XCTAssertEqual(step.callID, "call-1")
        XCTAssertEqual(step.kind, .pageOpen)
        XCTAssertEqual(step.tool, "browser_navigate")
        XCTAssertEqual(step.target, "example.com")
        XCTAssertEqual(step.outcome, .denied)
        XCTAssertEqual(step.reason, .ownerDenied)
        XCTAssertEqual(step.counts.files, 2)
        XCTAssertNil(step.counts.results)
        XCTAssertEqual(step.durationMs, 12)
        XCTAssertFalse(event.isTerminal)
    }

    /// The wire's `unknown` outcome is a known value (the engine never
    /// saw the search finish), distinct from a future outcome.
    func testToolStepUnknownOutcomeIsNotSeen() throws {
        let event = try decode(
            #"{"type":"tool_step","call_id":"call-2","agent":0,"depth":0,"kind":"web_search","tool":"web_search","target":null,"outcome":"unknown","reason":null,"counts":{},"started_at":"2026-12-14T00:00:00+00:00","duration_ms":null}"#
        )
        guard case .toolStep(let step) = event else {
            XCTFail("expected a tool step, got \(event)")
            return
        }
        XCTAssertEqual(step.outcome, .notSeen)
        XCTAssertFalse(step.outcome.isUnknown)
        XCTAssertNil(step.reason)
        XCTAssertNil(step.durationMs)
    }

    func testDone() throws {
        XCTAssertEqual(try decode(#"{"type":"done"}"#), .done)
    }

    func testError() throws {
        let event = try decode(#"{"type":"error","code":"quota","message":"window used up"}"#)
        XCTAssertEqual(event, .error(code: .quota, message: "window used up", detail: nil))
    }

    func testApprovalEventsDecodeFromSSEAndKeepTheStreamOpen() throws {
        var parser = SSEParser()
        let frames = parser.feed(Data((
            """
            id: 8
            event: approval_requested
            data: {"type":"approval_requested","approval_id":"a1","category":"system_settings","summary":"Change a setting"}

            id: 9
            event: approval_resolved
            data: {"type":"approval_resolved","approval_id":"a1","status":"allowed"}

            id: 10
            event: done
            data: {"type":"done"}

            """ + "\n").utf8
        ))
        XCTAssertEqual(frames.map(\.id), ["8", "9", "10"])
        let events = try frames.map { try decode($0.data) }
        XCTAssertEqual(events, [
            .approvalRequested(ApprovalRequestedEvent(id: "a1", category: .systemSettings, categories: [.systemSettings], summary: "Change a setting")),
            .approvalResolved(id: "a1", status: .allowed),
            .done,
        ])
        XCTAssertEqual(events.map(\.isTerminal), [false, false, true])
    }

    func testUnknownApprovalCategoryDecodes() throws {
        let event = try decode(#"{"type":"approval_requested","approval_id":"a1","category":"none","summary":"Change"}"#)
        XCTAssertEqual(
            event,
            .approvalRequested(ApprovalRequestedEvent(id: "a1", category: .unknown(raw: "none"), categories: [.unknown(raw: "none")], summary: "Change"))
        )
    }

    /// Every category the approval covers decodes from the event, in the
    /// engine's order; absent or empty from an older engine reads as the
    /// single category, and an unknown value decodes as `.unknown`.
    func testApprovalRequestedCategoriesDecode() throws {
        let event = try decode(
            #"{"type":"approval_requested","approval_id":"a1","category":"payment","categories":["web_browsing","payment"],"summary":"Pay"}"#
        )
        XCTAssertEqual(
            event,
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .payment,
                    categories: [.webBrowsing, .payment], summary: "Pay"
                )
            )
        )

        let empty = try decode(
            #"{"type":"approval_requested","approval_id":"a1","category":"memory","categories":[],"summary":"Remember"}"#
        )
        XCTAssertEqual(
            empty,
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .memory, categories: [.memory],
                    summary: "Remember"
                )
            )
        )

        let unknown = try decode(
            #"{"type":"approval_requested","approval_id":"a1","category":"send","categories":["teleport","send"],"summary":"Send"}"#
        )
        XCTAssertEqual(
            unknown,
            .approvalRequested(
                ApprovalRequestedEvent(
                    id: "a1", category: .send,
                    categories: [.unknown(raw: "teleport"), .send], summary: "Send"
                )
            )
        )
    }

    func testUnknownApprovalResolutionDecodesAsUnknown() throws {
        let wire = #"{"type":"approval_resolved","approval_id":"a1","status":"pending"}"#
        XCTAssertEqual(
            try decode(wire),
            .approvalResolved(id: "a1", status: .unknown("pending"))
        )
    }

    /// An unknown event type is skipped while the resume cursor still
    /// advances past it, so the stream survives a newer engine's event.
    func testUnknownTypeIsSkippedAndTheResumeCursorStillAdvances() throws {
        var parser = SSEParser()
        let frames = parser.feed(Data((
            """
            id: 8
            event: heartbeat
            data: {"type":"heartbeat"}

            id: 9
            event: text_delta
            data: {"type":"text_delta","text":"Hello"}

            id: 10
            event: done
            data: {"type":"done"}

            """ + "\n").utf8
        ))
        XCTAssertEqual(frames.map(\.id), ["8", "9", "10"])
        var lastEventID: String?
        var events: [RunEvent] = []
        for frame in frames {
            let event = try decodeRunEventFrame(frame, decoder: JSONDecoder())
            lastEventID = frame.id ?? lastEventID
            if let event { events.append(event) }
        }
        XCTAssertEqual(events, [.textDelta("Hello"), .done])
        XCTAssertEqual(lastEventID, "10")
    }

    /// A known type with a broken body still fails instead of being skipped.
    func testKnownTypeWithBrokenBodyStillFails() {
        let frame = SSEFrame(id: "11", event: "text_delta", data: #"{"type":"text_delta"}"#)
        XCTAssertThrowsError(try decodeRunEventFrame(frame, decoder: JSONDecoder()))
    }

    func testModelsMirrorOpenAPI() throws {
        let decoder = JSONDecoder()
        let conversation = try decoder.decode(
            ConversationOut.self,
            from: Data(#"{"id":"c1","title":"Chat","created_at":"2026-12-10T04:00:00Z","origin":"chat","title_kind":"literal"}"#.utf8)
        )
        XCTAssertEqual(conversation.id, "c1")
        XCTAssertEqual(conversation.title, "Chat")
        XCTAssertEqual(conversation.createdAt, "2026-12-10T04:00:00Z")
        XCTAssertEqual(conversation.origin, .chat)

        let message = try decoder.decode(
            MessageOut.self,
            from: Data(#"{"id":"m1","conversation_id":"c1","role":"user","text":"hi","created_at":"2026-12-10T04:00:00Z"}"#.utf8)
        )
        XCTAssertEqual(message.conversationID, "c1")
        XCTAssertEqual(message.role, "user")

        let run = try decoder.decode(CreatedRun.self, from: Data(#"{"run_id":"r1"}"#.utf8))
        XCTAssertEqual(run.runID, "r1")

        let version = try decoder.decode(
            VersionOut.self,
            from: Data(#"{"api_version":1,"engine_version":"0.1.0"}"#.utf8)
        )
        XCTAssertEqual(version.apiVersion, 1)
        XCTAssertEqual(version.engineVersion, "0.1.0")
        XCTAssertNil(version.engineBuild)
        let built = try decoder.decode(
            VersionOut.self,
            from: Data(#"{"api_version":3,"engine_version":"0.1.0","engine_build":"abc"}"#.utf8)
        )
        XCTAssertEqual(built.engineBuild, "abc")

        let health = try decoder.decode(HealthOut.self, from: Data(#"{"status":"ok"}"#.utf8))
        XCTAssertEqual(health.status, "ok")
    }
}
