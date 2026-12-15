import Foundation
import XCTest
@testable import MaxKit

/// Task 407: decoding, result mapping, one refresh against fakes.
final class BackgroundWakeTests: XCTestCase {

    func testDecodesWakeUpsAndRejectsOthers() {
        let reply = backgroundWake(userInfo: [
            "aps": ["content-available": 1], "kind": "background",
            "event": "reply", "conversation_id": "c1", "run_id": "r1"])
        XCTAssertEqual(reply, BackgroundWake(
            event: .reply, conversationID: "c1", approvalID: nil,
            requestID: nil, runID: "r1"))
        // Each event's id; a newer engine's event still refreshes.
        let events: [(String, BackgroundWake.Event)] = [
            ("approval", .approval), ("secret_request", .secretRequest),
            ("run_ended", .runEnded), ("goal_done", .unknown)]
        for (event, expected) in events {
            XCTAssertEqual(backgroundWake(userInfo: [
                "kind": "background", "event": event])?.event, expected)
        }
        XCTAssertEqual(backgroundWake(userInfo: [
            "kind": "background", "event": "approval", "approval_id": "a1",
        ])?.approvalID, "a1")
        XCTAssertNil(backgroundWake(userInfo: ["kind": "run_finished"]))
        XCTAssertNil(backgroundWake(userInfo: ["event": "reply"]))
        let malformed = backgroundWake(userInfo: [
            "kind": "background", "event": "reply",
            "conversation_id": "", "run_id": 42])
        XCTAssertNil(malformed?.conversationID)
        XCTAssertNil(malformed?.runID)
    }

    func testResultAndCacheDecisions() {
        let results: [(Bool, Bool, Bool, BackgroundRefreshResult)] = [
            (false, true, true, .failed), (true, true, false, .newData),
            (true, false, true, .newData), (true, false, false, .noData),
        ]
        for (reached, changed, pending, expected) in results {
            XCTAssertEqual(backgroundRefreshResult(
                reachedEngine: reached, cacheChanged: changed,
                namedApprovalPending: pending), expected)
        }
        let messages = [Self.message("m1", conversationID: "c1")]
        let existing = ChatCache(
            version: ChatCache.currentVersion, scope: "pairing-a",
            conversationID: "c1", messages: messages,
            savedAt: Date(timeIntervalSince1970: 1_796_870_400))
        XCTAssertFalse(backgroundCacheChanged(
            existing: existing, scope: "pairing-a", conversationID: "c1",
            messages: messages))
        let changed: [(ChatCache?, String, String, [MessageOut])] = [
            (nil, "pairing-a", "c1", messages), (existing, "pairing-b", "c1", messages),
            (existing, "pairing-a", "c2", messages),
            (existing, "pairing-a", "c1", messages + [Self.message("m2", conversationID: "c1")])]
        for (cache, scope, id, fetched) in changed {
            XCTAssertTrue(backgroundCacheChanged(
                existing: cache, scope: scope, conversationID: id, messages: fetched))
        }
    }

    /// Caches the main chat, not the newer scheduled one named; a
    /// repeat is `.noData`, unreachable `.failed`, a named approval
    /// still pending is new data on its own.
    func testRefresh() async throws {
        let store = ChatCacheStore(directory: try temporaryDirectory())
        let conversations = [
            Self.conversation("c1", .chat, "2026-12-10T08:00:00Z"),
            Self.conversation("c2", .scheduled, "2026-12-10T09:00:00Z")]
        let calls = BackgroundRefreshCalls(
            conversations: { conversations },
            messages: { [Self.message("m1", conversationID: $0)] },
            pendingApprovalIDs: { [] })
        let wake = BackgroundWake(event: .runEnded, conversationID: "c2",
            approvalID: nil, requestID: nil, runID: "r1")
        let first = await runBackgroundRefresh(
            wake: wake, calls: calls, scope: "pairing-a", cacheStore: store)
        XCTAssertEqual(first, .newData)
        XCTAssertEqual(try store.load()?.conversationID, "c1")
        let repeated = await runBackgroundRefresh(
            wake: wake, calls: calls, scope: "pairing-a", cacheStore: store)
        XCTAssertEqual(repeated, .noData)
        let unreachable = BackgroundRefreshCalls(
            conversations: { throw URLError(.cannotConnectToHost) },
            messages: { _ in [] }, pendingApprovalIDs: { [] })
        let failed = await runBackgroundRefresh(
            wake: nil, calls: unreachable, scope: "pairing-a", cacheStore: store)
        XCTAssertEqual(failed, .failed)
        XCTAssertEqual(try store.load()?.conversationID, "c1")
        let approval = BackgroundRefreshCalls(
            conversations: { [] }, messages: { _ in [] },
            pendingApprovalIDs: { ["a1"] })
        let approvalWake = BackgroundWake(event: .approval, conversationID: nil,
            approvalID: "a1", requestID: nil, runID: nil)
        let approved = await runBackgroundRefresh(
            wake: approvalWake, calls: approval, scope: "pairing-a",
            cacheStore: store)
        XCTAssertEqual(approved, .newData)
    }

    private static func message(_ id: String, conversationID: String) -> MessageOut {
        MessageOut(id: id, conversationID: conversationID, role: "assistant",
            text: "Reply", createdAt: "2026-12-10T08:00:00Z", failure: nil)
    }

    private static func conversation(
        _ id: String, _ origin: ConversationOrigin, _ lastMessageAt: String?
    ) -> ConversationOut {
        ConversationOut(id: id, title: nil, createdAt: "2026-12-10T08:00:00Z",
            displayTitle: nil, lastMessageAt: lastMessageAt, preview: nil,
            approvalMode: nil, origin: origin, titleKind: .literal)
    }

    private func temporaryDirectory() throws -> URL {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: directory) }
        return directory
    }
}
