import Foundation
import XCTest
@testable import MaxKit

final class PendingChatStoreTests: XCTestCase {
    func testWaitingAndUncertainMessagesSurviveReopenUntilAcknowledged() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = PendingChatStore(directory: directory)
        XCTAssertEqual(try store.load(), [])
        let first = PendingChatSend(
            id: UUID(), conversationID: "a", text: "First", date: Date(timeIntervalSince1970: 1),
            spokenLanguage: "tr", dictated: true
        )
        var second = PendingChatSend(
            id: UUID(), conversationID: "b", text: "Second", date: Date(timeIntervalSince1970: 2),
            spokenLanguage: nil, dictated: false
        )
        try store.save(first)
        try store.save(second)
        second.phase = .review
        try store.save(second)

        let reopened = PendingChatStore(directory: directory)
        XCTAssertEqual(try reopened.load(), [first, second])
        XCTAssertTrue(first.phase.mayPost(queueSupported: true))
        XCTAssertFalse(second.phase.mayPost(queueSupported: false))
        XCTAssertFalse(second.phase.mayPost(queueSupported: true))
        try reopened.acknowledge(first.id)
        try reopened.acknowledge(first.id)
        XCTAssertEqual(try store.load(), [second])
    }

    func testOnlyAnAdvertisedQueueCanRetryAnUnacknowledgedPost() throws {
        let decoder = JSONDecoder()
        let oldData = Data(#"{"api_version":2,"engine_version":"0.1.0"}"#.utf8)
        let newData = Data(#"{"api_version":2,"engine_version":"0.1.0","chat_queue":true}"#.utf8)
        let old = try decoder.decode(VersionOut.self, from: oldData)
        let new = try decoder.decode(VersionOut.self, from: newData)
        XCTAssertFalse(PendingChatSend.Phase.postedWithID.mayPost(queueSupported: old.chatQueue == true))
        XCTAssertTrue(PendingChatSend.Phase.postedWithID.mayPost(queueSupported: new.chatQueue == true))
    }
}
