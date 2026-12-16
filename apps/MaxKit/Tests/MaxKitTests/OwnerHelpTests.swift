import Foundation
import XCTest
@testable import MaxKit

/// Task 249 slice b: owner help on the client — events decode, one
/// card per request, the push opens the chat, nothing typed is kept.
final class OwnerHelpTests: XCTestCase {

    private func decode(_ json: String) throws -> RunEvent {
        try JSONDecoder().decode(RunEvent.self, from: Data(json.utf8))
    }

    func testDecodesHelpEvents() throws {
        let requested = try decode(#"{"type":"help_requested","request_id":"h1","kind":"payment"}"#)
        XCTAssertEqual(requested, .helpRequested(HelpRequestedEvent(id: "h1", kind: .payment)))
        XCTAssertFalse(requested.isTerminal)
        let resolved = try decode(#"{"type":"help_resolved","request_id":"h1","status":"continued"}"#)
        XCTAssertEqual(resolved, .helpResolved(id: "h1", status: .continued))
        // A kind this build does not know decodes as unknown, not a failure.
        let unknown = try decode(#"{"type":"help_requested","request_id":"h2","kind":"biometric"}"#)
        XCTAssertEqual(
            unknown, .helpRequested(HelpRequestedEvent(id: "h2", kind: .unknown(raw: "biometric"))))
    }

    func testTranscriptHoldsOnePendingCardAndResolvesIt() {
        let owner = ChatMessage(id: UUID(), role: .owner, text: "Buy it", date: Date(), failure: nil)
        var transcript = ChatTranscript.idle(messages: [owner])
        transcript.isRunning = true
        let event = RunEvent.helpRequested(HelpRequestedEvent(id: "h1", kind: .login))
        transcript = applying(event, at: Date(), to: transcript)
        transcript = applying(event, at: Date(), to: transcript)  // replayed: one card
        XCTAssertEqual(transcript.helpRequests.count, 1)
        XCTAssertTrue(transcript.hasPendingHelp)
        XCTAssertEqual(transcript.pendingCard, .help("h1"))
        // The live card shows; the typing dots step aside for the card.
        XCTAssertTrue(showsLiveBrowserCard(transcript))
        XCTAssertFalse(showsChatTypingIndicator(transcript))
        XCTAssertEqual(chatTimelineRows(transcript).last?.id, .help("h1"))
        transcript = applying(
            .helpResolved(id: "h1", status: .continued), at: Date(), to: transcript)
        XCTAssertFalse(transcript.hasPendingHelp)
        XCTAssertEqual(transcript.helpRequests.first?.status, .continued)
        XCTAssertNil(transcript.pendingCard)
    }

    func testHelpPushOpensItsChat() {
        let payload: [String: Any] = [
            "kind": "owner_help", "request_id": "h1", "help_kind": "login",
            "run_id": "r1", "conversation_id": "c1",
        ]
        let kind = pushKind(userInfo: payload)
        XCTAssertEqual(kind, .ownerHelp(conversationID: "c1", runID: "r1"))
        XCTAssertEqual(kind.map(pushDestination), .conversation("c1", runID: "r1"))
        // Help needs the owner's answer, but its card is already in
        // the app, so it is quiet in the foreground and banners only
        // in the background (task 884).
        XCTAssertEqual(
            pushPresentation(kind: kind, appInForeground: true, openConversationID: "c1"),
            .quiet
        )
        XCTAssertEqual(
            pushPresentation(kind: kind, appInForeground: false, openConversationID: "c1"),
            .banner
        )
    }
}
