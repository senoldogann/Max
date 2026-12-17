import Foundation
import MaxKitCore
import XCTest

/// Task 838: the app echoes `push_opened` with the id the engine logged on `push_sent`.
final class PushReceiptTests: XCTestCase {
    func testOpenedLineCarriesThePushID() {
        let id = "0B5E5B6E-2A9E-4C7A-9E4F-3A9B0D5C6E7F"
        XCTAssertEqual(PushReceipt.idKey, "push_id")
        XCTAssertEqual(
            PushReceipt.openedLogLine(userInfo: [PushReceipt.idKey: id]),
            "push_opened apns_id=0b5e5b6e-2a9e-4c7a-9e4f-3a9b0d5c6e7f"
        )
    }

    func testMissingAndMalformedIDsEchoNothing() {
        XCTAssertNil(PushReceipt.openedLogLine(userInfo: [:]))
        XCTAssertNil(PushReceipt.openedLogLine(userInfo: [PushReceipt.idKey: "not-a-uuid"]))
        XCTAssertNil(PushReceipt.openedLogLine(userInfo: [PushReceipt.idKey: 42]))
        XCTAssertNil(PushReceipt.openedLogLine(userInfo: [PushReceipt.idKey: ""]))
    }

    func testOldAndNewPayloadsBothDecodeAndOnlyTheNewOneEchoes() {
        let legacy: [String: Any] = [
            "kind": "run_finished", "conversation_id": "c1", "run_id": "r1"
        ]
        let current = legacy.merging([PushReceipt.idKey: UUID().uuidString]) { _, new in new }
        XCTAssertNil(PushReceipt.openedLogLine(userInfo: legacy))
        XCTAssertNotNil(PushReceipt.openedLogLine(userInfo: current))
    }
}
