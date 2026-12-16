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

        // Loading drops the spoken language an older build journaled
        // (task 888); everything else about the entry survives.
        var loadedFirst = first
        loadedFirst.spokenLanguage = nil
        let reopened = PendingChatStore(directory: directory)
        XCTAssertEqual(try reopened.load(), [loadedFirst, second])
        XCTAssertTrue(first.phase.mayPost(queueSupported: true))
        XCTAssertFalse(second.phase.mayPost(queueSupported: false))
        XCTAssertFalse(second.phase.mayPost(queueSupported: true))
        try reopened.acknowledge(first.id)
        try reopened.acknowledge(first.id)
        XCTAssertEqual(try store.load(), [second])
    }

    func testMigrationMovesOnlyThisEndpointsLegacyJournal() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "Still waiting", date: Date(timeIntervalSince1970: 1),
            spokenLanguage: nil, dictated: false
        )
        let other = PendingChatSend(
            id: UUID(), conversationID: "b", text: "For another Mac", date: Date(timeIntervalSince1970: 2),
            spokenLanguage: nil, dictated: false
        )
        let legacy = root.appendingPathComponent("legacy-scope", isDirectory: true)
        let otherScope = root.appendingPathComponent("other-mac-scope", isDirectory: true)
        try PendingChatStore(directory: legacy).save(post)
        try PendingChatStore(directory: otherScope).save(other)

        try migrateLegacyPendingChatScope(root: root, legacyScope: "legacy-scope", currentScope: "new-scope")

        let current = PendingChatStore(directory: root.appendingPathComponent("new-scope", isDirectory: true))
        XCTAssertEqual(try current.load(), [post])
        XCTAssertFalse(FileManager.default.fileExists(atPath: legacy.path))
        // Another endpoint's journal is never moved into this one.
        XCTAssertEqual(try PendingChatStore(directory: otherScope).load(), [other])
        // Nothing left to move is not an error.
        try migrateLegacyPendingChatScope(root: root, legacyScope: "legacy-scope", currentScope: "new-scope")
        XCTAssertEqual(try current.load(), [post])
    }

    func testTheScopeSurvivesATokenRotation() async {
        let url = URL(string: "http://127.0.0.1:8770")!
        let diagnostics = DiagnosticsLog(snapshotStore: nil, limit: 10)
        let first = MaxClient(baseURL: url, deviceToken: "first-token", session: .shared, diagnostics: diagnostics)
        let rotated = MaxClient(
            baseURL: url, deviceToken: "rotated-token", session: .shared, diagnostics: diagnostics
        )
        let firstScope = first.pendingChatScope()
        let rotatedScope = rotated.pendingChatScope()
        let firstLegacy = await first.legacyPendingChatScope()
        let rotatedLegacy = await rotated.legacyPendingChatScope()
        XCTAssertEqual(firstScope, rotatedScope)
        XCTAssertNotEqual(firstLegacy, rotatedLegacy)
        XCTAssertNotEqual(firstScope, firstLegacy)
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
