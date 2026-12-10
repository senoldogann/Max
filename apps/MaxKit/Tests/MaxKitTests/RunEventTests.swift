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

    func testDone() throws {
        XCTAssertEqual(try decode(#"{"type":"done"}"#), .done)
    }

    func testError() throws {
        let event = try decode(#"{"type":"error","code":"quota","message":"window used up"}"#)
        XCTAssertEqual(event, .error(code: .quota, message: "window used up"))
    }

    func testUnknownTypeThrows() {
        XCTAssertThrowsError(try decode(#"{"type":"heartbeat"}"#)) { error in
            XCTAssertEqual(error as? RunEventDecodingError, .unknownType("heartbeat"))
        }
    }

    func testModelsMirrorOpenAPI() throws {
        let decoder = JSONDecoder()
        let conversation = try decoder.decode(
            ConversationOut.self,
            from: Data(#"{"id":"c1","title":"Chat","created_at":"2026-12-10T04:00:00Z"}"#.utf8)
        )
        XCTAssertEqual(conversation.id, "c1")
        XCTAssertEqual(conversation.title, "Chat")
        XCTAssertEqual(conversation.createdAt, "2026-12-10T04:00:00Z")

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

        let health = try decoder.decode(HealthOut.self, from: Data(#"{"status":"ok"}"#.utf8))
        XCTAssertEqual(health.status, "ok")
    }
}
