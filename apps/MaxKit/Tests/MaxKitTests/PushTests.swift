import Foundation
import XCTest
@testable import MaxKit

/// The pure push parts: token hex encoding and the environment mapping.
/// No APNs, network or notification center.
final class PushTests: XCTestCase {

    // MARK: - Hex token

    func testHexTokenEncoding() {
        XCTAssertEqual(hexPushToken(Data([0x00, 0x0f, 0x10, 0xff, 0xab])), "000f10ffab")
        XCTAssertEqual(hexPushToken(Data([0xde, 0xad, 0xbe, 0xef])), "deadbeef")
    }

    func testHexTokenEncodingOfEmptyToken() {
        XCTAssertEqual(hexPushToken(Data()), "")
    }

    // MARK: - Environment

    func testEnvironmentMapping() {
        XCTAssertEqual(pushEnvironment(isDebugBuild: true), .sandbox)
        XCTAssertEqual(pushEnvironment(isDebugBuild: false), .production)
        XCTAssertEqual(PushEnvironment.sandbox.rawValue, "sandbox")
        XCTAssertEqual(PushEnvironment.production.rawValue, "production")
    }
}

extension PushTests {

    // MARK: - Payload decoding

    func testDecodesApprovalPayload() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL", "alert": ["title": "Max", "body": "Pay?"]],
            "kind": "approval",
            "approval_id": "appr_123",
            "summary": "Pay the invoice",
            "title_key": "browser_submit_form",
        ]
        XCTAssertEqual(
            pushKind(userInfo: payload),
            .approval(
                id: "appr_123", summary: "Pay the invoice", titleKey: .browserSubmitForm
            )
        )
    }

    func testDecodesAStoredTextApprovalTitleKey() {
        // Task 319 round 2: the title key rides the payload so the app
        // can refuse an Allow for a stored-text approval even if the
        // category said otherwise; an older engine sent none.
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL_OPEN"],
            "kind": "approval",
            "approval_id": "appr_124",
            "summary": "Memory: memory_append",
            "title_key": "memory_append",
        ]
        XCTAssertEqual(
            pushKind(userInfo: payload),
            .approval(id: "appr_124", summary: "Memory: memory_append", titleKey: .memoryAppend)
        )
        let older: [String: Any] = [
            "kind": "approval", "approval_id": "appr_125", "summary": "Pay?",
        ]
        XCTAssertEqual(
            pushKind(userInfo: older),
            .approval(id: "appr_125", summary: "Pay?", titleKey: nil)
        )
    }

    func testRejectsApprovalCategoryWithoutKind() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL"],
            "approval_id": "appr_9",
            "summary": "Pay the invoice",
        ]
        XCTAssertNil(pushKind(userInfo: payload))
    }

    func testRejectsNumericApprovalID() {
        let payload: [String: Any] = [
            "aps": ["category": "APPROVAL"],
            "kind": "approval",
            "approval_id": 42,
            "summary": "Pay the invoice",
        ]
        XCTAssertNil(pushKind(userInfo: payload))
    }

    func testDecodesRunFinishedWithItsChatAndBlocked() {
        let finished: [String: Any] = [
            "aps": ["alert": ["title": "Daily summary"]],
            "kind": "run_finished",
            "run_id": "r1",
            "conversation_id": "c7",
        ]
        XCTAssertEqual(
            pushKind(userInfo: finished), .runFinished(conversationID: "c7", runID: "r1")
        )
        // A finished run without its chat is not one tap can open.
        XCTAssertNil(pushKind(userInfo: ["kind": "run_finished"]))
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_blocked"]), .runBlocked(resetsAt: nil))
        XCTAssertEqual(pushKind(userInfo: ["kind": "run_failed"]), .runFailed)
        XCTAssertEqual(pushKind(userInfo: ["kind": "schedule_disabled"]), .scheduleDisabled)
    }

    func testDecodesBlockedResetTime() {
        let payload: [String: Any] = [
            "kind": "run_blocked",
            "run_id": "run-1",
            "resets_at": 1_796_883_000,
        ]
        XCTAssertEqual(pushKind(userInfo: payload), .runBlocked(resetsAt: 1_796_883_000))
    }

    func testIgnoresNonIntegerBlockedResetTime() {
        let payload: [String: Any] = [
            "kind": "run_blocked",
            "run_id": "run-1",
            "resets_at": "tomorrow",
        ]
        XCTAssertEqual(pushKind(userInfo: payload), .runBlocked(resetsAt: nil))
    }

    func testRejectsUnknownAndMalformedPayloads() {
        XCTAssertNil(pushKind(userInfo: [:]))
        XCTAssertNil(pushKind(userInfo: ["kind": "something_else"]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval"]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval", "approval_id": ""]))
        XCTAssertNil(pushKind(userInfo: ["kind": "approval", "approval_id": true]))
        XCTAssertNil(pushKind(userInfo: ["aps": ["category": "OTHER"]]))
    }
}
