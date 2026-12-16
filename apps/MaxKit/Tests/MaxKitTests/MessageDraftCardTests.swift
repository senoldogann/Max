import Foundation
import SwiftUI
import XCTest
@testable import MaxKit

#if os(macOS)
    import AppKit
#endif

/// Task 866: message draft items into chat cards and the draft action answers.
final class MessageDraftCardTests: XCTestCase {

    private func message(schema: Int?, items: [MessageItemOut]?) -> MessageOut {
        var message = MessageOut(
            id: String(repeating: "c", count: 32),
            conversationID: "chat",
            role: "assistant",
            text: "Saved.\n\nMessage draft saved.",
            createdAt: "2026-12-16T12:00:00+00:00",
            failure: nil
        )
        message.itemsSchema = schema
        message.items = items
        return message
    }

    private let fallback = "Message draft saved."

    func testADraftMapsToACardAndDropsItsFallback() throws {
        let item = MessageItemOut(
            id: "draft-1", type: "message_draft", fallback: fallback,
            to: ["+15551234567"], preview: "See you at six."
        )
        let mapped = try chatMessage(from: message(schema: 1, items: [item]))
        XCTAssertEqual(mapped.text, "Saved.")
        let card = try XCTUnwrap(mapped.messageDraftCards.first)
        XCTAssertEqual(card.id, "draft-1")
        XCTAssertEqual(card.recipient, "+15551234567")
        XCTAssertEqual(card.preview, "See you at six.")
        XCTAssertEqual(card.fallback, fallback)
    }

    func testAnUnknownEnvelopeAndAnotherItemTypeDrawNoDraft() throws {
        let mail = MessageItemOut(
            id: "mail-1", type: "mail_draft", fallback: "f",
            subject: "Lunch", to: ["a@b.c"], preview: "Noon?", messageID: "m@x"
        )
        let newer = try chatMessage(from: message(schema: 2, items: [mail]))
        XCTAssertTrue(newer.messageDraftCards.isEmpty)
        XCTAssertEqual(newer.messageDraftCards.count, 0)
        let unknown = try chatMessage(
            from: message(schema: 1, items: [MessageItemOut(id: "q", type: "other", fallback: "f")])
        )
        XCTAssertTrue(unknown.messageDraftCards.isEmpty)
    }

    func testTheWireRecipientIsAListAndTheActionAnswerDecodes() throws {
        let itemJSON = #"{"id":"draft-1","type":"message_draft","fallback":"f","to":["+15551234567"],"preview":"Hi"}"#
        let item = try JSONDecoder().decode(MessageItemOut.self, from: Data(itemJSON.utf8))
        XCTAssertEqual(item.to, ["+15551234567"])
        let outJSON = #"{"id":"draft-1","to":"+15551234567","text":"Edited","status":"sent"}"#
        let out = try JSONDecoder().decode(MessageDraftOut.self, from: Data(outJSON.utf8))
        XCTAssertEqual(out.to, "+15551234567")
        XCTAssertEqual(out.status, .sent)
        XCTAssertEqual(MessageDraftStatus(rawValue: "discarded"), .discarded)
        let future = MessageDraftStatus(rawValue: "scheduled")
        XCTAssertTrue(future.isUnknown)
        XCTAssertEqual(future.rawValue, "scheduled")
    }

    func testALoadedDraftGivesEditAllTwoThousandCharacters() {
        let full = String(repeating: "a", count: 2000)
        let card = MessageDraftCard(
            id: "draft-1", recipient: "+15551234567",
            preview: String(full.prefix(280)), fallback: fallback
        )
        var review = MessageDraftReviewState(card: card)
        XCTAssertFalse(review.isLoaded)
        XCTAssertNil(review.sendRevision)
        review.apply(
            MessageDraftOut(
                id: "draft-1", to: "+15551234567", text: full, status: .pending,
                revision: "rev-1"
            )
        )
        review.beginEdit()
        XCTAssertTrue(review.isEditing)
        XCTAssertEqual(review.editText, full)
        XCTAssertEqual(review.editText.count, 2000)
        XCTAssertEqual(review.sendRevision, "rev-1")
    }

    func testChangedDraftRefusalIsTypedAndReloadChangesTheSendRevision() {
        var review = MessageDraftReviewState(
            card: MessageDraftCard(
                id: "draft-1", recipient: "+1", preview: "short", fallback: fallback
            )
        )
        review.apply(
            MessageDraftOut(
                id: "draft-1", to: "+1", text: "short", status: .pending, revision: "rev-1"
            )
        )
        XCTAssertEqual(review.sendRevision, "rev-1")
        let changed = MaxClientError.http(
            statusCode: 409, body: #"{"detail":{"code":"draft_changed"}}"#
        )
        XCTAssertTrue(isDraftChanged(changed))
        let stale = MaxClientError.http(
            statusCode: 409, body: #"{"detail":{"code":"draft_stale"}}"#
        )
        XCTAssertFalse(isDraftChanged(stale))
        review.apply(
            MessageDraftOut(
                id: "draft-1", to: "+1", text: "server edit", status: .pending,
                revision: "rev-2"
            )
        )
        XCTAssertEqual(review.sendRevision, "rev-2")
        XCTAssertEqual(review.text, "server edit")
    }

    func testRevisionWireDecodesOldAndNewAndSendBodyCarriesIt() throws {
        let old = #"{"id":"d","to":"+1","text":"Hi","status":"pending"}"#
        let new = #"{"id":"d","to":"+1","text":"Hi","status":"sent","revision":"rev-1"}"#
        let oldOut = try JSONDecoder().decode(MessageDraftOut.self, from: Data(old.utf8))
        XCTAssertNil(oldOut.revision)
        let newOut = try JSONDecoder().decode(MessageDraftOut.self, from: Data(new.utf8))
        XCTAssertEqual(newOut.revision, "rev-1")
        struct OldReader: Decodable {
            let id: String
            let to: String
            let text: String
            let status: String
        }
        let readByOld = try JSONDecoder().decode(OldReader.self, from: Data(new.utf8))
        XCTAssertEqual(readByOld.id, "d")
        let encoded = try JSONEncoder().encode(MessageDraftSendBody(revision: "rev-1"))
        XCTAssertEqual(String(decoding: encoded, as: UTF8.self), #"{"revision":"rev-1"}"#)
    }

    #if os(macOS)
        /// Task 939, from dot's review of the draft card: the To row
        /// truncated the middle of the exact recipient to one line, so at
        /// a narrow window or the largest Dynamic Type size the owner
        /// could approve a send to an address they could not read in
        /// full. The recipient now wraps: a 120-character recipient at
        /// the largest size in a narrow card takes several lines, where
        /// the truncated row kept the short recipient's height. The row
        /// keeps the `message-draft-to` identifier and carries the full
        /// recipient as its accessibility value for VoiceOver.
        @MainActor
        func testALongRecipientWrapsInsteadOfTruncating() {
            let long = String(repeating: "a", count: 108) + "@example.com"
            XCTAssertEqual(long.count, 120)
            let shortHeight = height(recipient: "a@b.c")
            let longHeight = height(recipient: long)
            XCTAssertGreaterThan(
                longHeight, shortHeight + 40,
                "the long recipient did not wrap onto more lines")
        }

        @MainActor
        private func height(recipient: String) -> CGFloat {
            let card = MessageDraftCard(
                id: "draft-1", recipient: recipient, preview: "Hi", fallback: fallback)
            let view = MessageDraftCardBlock(card, canAct: false)
                .environment(\.dynamicTypeSize, .accessibility5)
                .frame(width: 280)
            return NSHostingController(rootView: view).view.fittingSize.height
        }
    #endif
}
