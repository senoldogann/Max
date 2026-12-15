import Foundation
import XCTest
@testable import MaxKit

/// Regression for Task 474 (iOS recover run 150772056289): the root
/// displayed a new session before its start restored the owner's draft.
@MainActor
final class ChatEngineBackDraftTests: DeletedChatTestCase {
    func testEngineBackNeverDisplaysAnEmptyDraftOrLeavesTheOlderChat() async throws {
        let (old, store) = try makeSession()
        let draft = "An unsent draft"
        // Return to the older chat A after visiting B.
        try await open(old, "B")
        try await open(old, "A")
        old.setDraft(draft)
        await loseConnection(old)
        assertVisibleChat(old, draft: draft)

        let watch = Task { await old.pollOnce() }
        try await held("GET /v1/version").answer(versionJSON)
        try await held("GET /v1/conversations/A/messages").answer(messagesJSON("A", text: "from A after reconnect"))
        await settle(watch, "the authenticated watch finished recovering A")
        assertVisibleChat(old, draft: draft)

        let edited = draft + " edited during reconnect"
        let current: ChatSession
        if old.recoveredVersion(for: old.client, trigger: .engineBack) != nil {
            current = old
            assertVisibleChat(current, draft: draft)
            current.setDraft(edited)
        } else {
            // If the policy regresses to replacement, reproduce the same
            // observable window as the red probe with the held engine.
            current = try await replaceAsIOS(old, store: store) { next in
                try await self.withHeldStartOfCarriedChat {
                    self.assertVisibleChat(next, draft: draft)
                    next.setDraft(edited)
                }
            }
        }
        XCTAssertTrue(current === old, "A recovered chat should not be replaced")
        assertVisibleChat(current, draft: edited)
        XCTAssertTrue(current.transcript.messages.contains { $0.text == "from A after reconnect" })
    }

    /// The version is authenticated but the reload has failed three times.
    /// The existing fresh-start fallback still displays the real error.
    func testPersistentReloadFailureDoesNotMakeTheOldChatReusable() async throws {
        let (old, _) = try makeSession()
        try await open(old, "A")
        await loseConnection(old)
        for _ in 0..<ChatSession.reloadAttemptLimit {
            let watch = Task { await old.pollOnce() }
            try await held("GET /v1/version").answer(versionJSON)
            try await held("GET /v1/conversations/A/messages").answer(status: 500, body: #"{"detail":"failed"}"#)
            await settle(watch, "the failed reload finished")
            XCTAssertNil(old.recoveredVersion(for: old.client, trigger: .engineBack))
        }
        XCTAssertTrue(old.isConnected, "The root still needs the old live transition to start over")
    }

    private func withHeldStartOfCarriedChat(_ inspect: () -> Void) async throws {
        let version = try await held("GET /v1/version")
        let messages = try await held("GET /v1/conversations/A/messages")
        let mode = try await held("GET /v1/conversations/A")
        inspect()
        version.answer(versionJSON)
        messages.answer(messagesJSON("A", text: "from A after reconnect"))
        mode.answer(HeldEngine.conversationJSON("A"))
    }

    private func assertVisibleChat(
        _ session: ChatSession, draft: String, file: StaticString = #filePath, line: UInt = #line
    ) {
        XCTAssertTrue(session.canCompose, "The composer was disabled", file: file, line: line)
        XCTAssertEqual(session.draft, draft, "The enabled composer lost the draft", file: file, line: line)
        XCTAssertEqual(session.openConversationID, "A", "The older open chat changed", file: file, line: line)
    }
}

final class ChatReconnectIdentityTests: XCTestCase {
    func testOnlyMatchingIdentityAndAuthenticatedCompatibleRecoveryCanKeepAChat() throws {
        let url = try XCTUnwrap(URL(string: "https://fixture.invalid"))
        let otherURL = try XCTUnwrap(URL(string: "https://other.invalid"))
        let identity = ChatReconnectIdentity(baseURL: url, token: "fixture")
        let rotated = ChatReconnectIdentity(baseURL: url, token: "rotated")
        let moved = ChatReconnectIdentity(baseURL: otherURL, token: "fixture")
        let current = VersionOut(apiVersion: ClientVersion.current.apiVersion, engineVersion: "fixture")
        let incompatible = VersionOut(apiVersion: current.apiVersion + 1, engineVersion: "fixture")
        func candidate(
            _ trigger: ReconnectTrigger, _ replacement: ChatReconnectIdentity, _ version: VersionOut?
        ) -> VersionOut? {
            recoveredChatVersion(
                trigger: trigger, existing: identity, candidate: replacement, authenticatedRecovery: version
            )
        }

        XCTAssertEqual(candidate(.engineBack, identity, current), current)
        XCTAssertNil(candidate(.engineBack, rotated, current))
        XCTAssertNil(candidate(.engineBack, moved, current))
        XCTAssertNil(candidate(.engineBack, identity, nil))
        XCTAssertNil(candidate(.engineBack, identity, incompatible))
        XCTAssertNil(candidate(.tokenRejected("fixture"), identity, current))
        XCTAssertNil(candidate(.tokenRejected("fixture"), rotated, current))
    }
}
