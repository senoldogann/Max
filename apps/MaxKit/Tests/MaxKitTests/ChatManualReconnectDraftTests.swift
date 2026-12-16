import Foundation
import XCTest
@testable import MaxKit

/// Task 474: the Mac's manual Try again used to publish the offline
/// candidate even though its carried chat failed to open.
@MainActor
final class ChatManualReconnectDraftTests: DeletedChatTestCase {
    func testStillOfflineRetryKeepsAnOlderChatAndTheNextSendGoesThere() async throws {
        let (old, _) = try makeSession()
        try await open(old, "A")
        try await open(old, "B")

        try await exerciseManualRetry(old, selected: "B", messages: messagesJSON("B", text: "from B"))
    }

    func testStillOfflineRetryKeepsAnEmptyAskFirstChatAndTheNextSendGoesThere() async throws {
        let (old, _) = try makeSession()
        try await open(old, "A")
        // E exists because a mode was chosen, but is not on the chat list.
        let opening = Task { await old.open(conversationID: "E") }
        let askFirst = HeldEngine.conversationJSON("E").replacingOccurrences(of: "full_auto", with: "ask_risky")
        try await held("GET /v1/conversations/E").answer(askFirst)
        try await held("GET /v1/conversations/E/messages").answer("[]")
        await settle(opening, "the owner opened the empty ask-first chat")
        XCTAssertEqual(old.approvalMode, .askRisky)
        XCTAssertTrue(old.transcript.messages.isEmpty)

        try await exerciseManualRetry(old, selected: "E", messages: "[]")
        XCTAssertEqual(old.approvalMode, .askRisky)
    }

    private func exerciseManualRetry(
        _ old: ChatSession, selected: String, messages: String
    ) async throws {
        let draft = "Do not move this draft"
        old.setDraft(draft)
        await loseConnection(old)
        assertChat(old, selected: selected, draft: draft)

        // Exercise the same reuse rule the Mac and iPhone call, with the
        // old selected chat still visible while the retry is held.
        let retry = Task { await old.retryOfflineChat(for: old.client, trigger: .engineBack) }
        let version = try await held("GET /v1/version")
        assertChat(old, selected: selected, draft: draft)
        version.fail(.cannotConnectToHost)
        let offline = await retry.value
        XCTAssertEqual(offline, .keepOffline)
        XCTAssertEqual(old.connectionState, .lost)
        assertChat(old, selected: selected, draft: draft)

        // The live watch reloads the same existing selection, rather than
        // treating this as a new chat when the Mac starts answering.
        let polling = Task { await old.pollOnce() }
        try await held("GET /v1/version").answer(versionJSON)
        try await held("GET /v1/conversations/\(selected)/messages").answer(messages)
        await settle(polling, "the authenticated engine returned")
        let recovered = await old.retryOfflineChat(for: old.client, trigger: .engineBack)
        guard case .recovered = recovered else {
            return XCTFail("the root could not reuse the recovered chat")
        }
        assertChat(old, selected: selected, draft: draft)

        try await assertSendGoesTo(selected: selected, draft: draft, on: old)
    }

    private func assertSendGoesTo(selected: String, draft: String, on chat: ChatSession) async throws {
        let send = Task { await chat.send(spoken: false, language: "en") }
        if chat.openConversationID == nil {
            // Resolve an incorrect new conversation, if one is requested,
            // so the test reports its actual target rather than hanging.
            try await held("POST /v1/conversations").answer(HeldEngine.conversationJSON("N"))
        }
        await settle(send, "the draft was queued")
        let post = try XCTUnwrap(chat.posts.first)
        chat.setForegroundActive(true)
        let write = try await held("PUT /v1/conversations/\(post.conversationID)/messages/\(post.id.uuidString)")
        XCTAssertEqual(post.conversationID, selected, "the next send went to a different chat")
        XCTAssertTrue(write.bodyText.contains(draft))
    }

    private func assertChat(
        _ chat: ChatSession, selected: String, draft: String,
        file: StaticString = #filePath, line: UInt = #line
    ) {
        XCTAssertEqual(chat.openConversationID, selected, "the selected chat disappeared", file: file, line: line)
        XCTAssertEqual(chat.draft, draft, "the draft changed during recovery", file: file, line: line)
    }
}

final class ChatOfflineRetryPolicyTests: XCTestCase {
    func testOfflineRetryNeverReusesAChangedOrRejectedConnection() throws {
        let url = try XCTUnwrap(URL(string: "https://fixture.invalid"))
        let otherURL = try XCTUnwrap(URL(string: "https://other.invalid"))
        let current = ChatReconnectIdentity(baseURL: url, token: "fixture")
        let rotated = ChatReconnectIdentity(baseURL: url, token: "rotated")
        let moved = ChatReconnectIdentity(baseURL: otherURL, token: "fixture")
        func keep(_ trigger: ReconnectTrigger, _ replacement: ChatReconnectIdentity, _ state: ChatConnectionState) -> Bool {
            canRetryOfflineChat(trigger: trigger, existing: current, candidate: replacement, state: state)
        }

        XCTAssertTrue(keep(.engineBack, current, .lost))
        XCTAssertFalse(keep(.engineBack, rotated, .lost))
        XCTAssertFalse(keep(.engineBack, moved, .lost))
        XCTAssertFalse(keep(.tokenRejected("fixture"), current, .lost))
        XCTAssertFalse(keep(.engineBack, current, .staleToken))
        XCTAssertFalse(keep(.engineBack, current, .updateNeeded(.app)))
    }

    /// Regression for task 474 fix 0e0bd56d, found while merging main's #538
    /// pairing guard into this branch (review-533): a `leavePairing()` landing
    /// during `retryOfflineChat`'s poll reinstalled connected sessions.
    func testLeavingPairingDuringOfflineRetryEndsTheAttemptAndInstallsNothing() {
        let version = VersionOut(apiVersion: ClientVersion.current.apiVersion, engineVersion: "fixture")
        func land(_ result: OfflineChatRetry, leaving: Bool) -> OfflineRetryLanding {
            // What leavePairing() leaves behind while it awaits shutDown():
            // still offline, on the same chat.
            offlineRetryLanding(
                result, isCancelled: false, isLeavingPairing: leaving,
                sameChat: true, stillOffline: true, isUnavailable: false
            )
        }

        for result in [OfflineChatRetry.recovered(version), .startReplacement, .keepOffline] {
            XCTAssertEqual(land(result, leaving: true), .endAttempt(unavailable: true), "\(result)")
        }
        var machine = ReconnectMachine<ReconnectTrigger>()
        XCTAssertEqual(machine.apply(.request(.engineBack)), .run(.engineBack))
        XCTAssertEqual(machine.apply(.request(.engineBack)), .none)
        XCTAssertEqual(
            machine.apply(.finish(dropPending: true)), .none,
            "a queued retry ran after leaving pairing"
        )

        XCTAssertEqual(land(.recovered(version), leaving: false), .retain)
        XCTAssertEqual(land(.startReplacement, leaving: false), .replace)
        XCTAssertEqual(land(.keepOffline, leaving: false), .keepOffline)
    }
}
