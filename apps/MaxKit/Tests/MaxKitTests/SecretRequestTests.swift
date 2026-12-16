import Foundation
import XCTest
@testable import MaxKit

/// The secret card's pure logic: transcript events, the title in both
/// languages, the waiting caption and the wire decoding. The typed
/// value is never part of any of these values.
final class SecretRequestTests: XCTestCase {

    private let now = Date(timeIntervalSince1970: 1_000)

    private func running() -> ChatTranscript {
        startingRun(with: "Sign in for me", at: now, in: .idle(messages: []))
    }

    private func requested(
        _ id: String, in transcript: ChatTranscript
    ) -> ChatTranscript {
        applying(
            .secretRequested(
                SecretRequestedEvent(
                    id: id, label: "Example password", reason: "To sign in",
                    site: "example.com", kind: .password
                )
            ),
            at: now,
            to: transcript
        )
    }

    func testRequestedSecretIsPendingAndWaits() {
        let transcript = requested("s1", in: running())

        XCTAssertEqual(transcript.secretRequests.count, 1)
        XCTAssertEqual(transcript.secretRequests[0].site, "example.com")
        XCTAssertEqual(transcript.secretRequests[0].status, .pending)
        XCTAssertTrue(transcript.hasPendingSecretRequest)
        XCTAssertEqual(transcript.pendingSecretRequest?.id, "s1")
        XCTAssertFalse(showsChatTypingIndicator(transcript))
        XCTAssertEqual(
            chatStatusLine(
                for: transcript, pendingCardVisible: false, locale: Locale(identifier: "tr")
            )?.text,
            "Bilgi gerekiyor"
        )
        XCTAssertEqual(
            chatStatusLine(
                for: transcript, pendingCardVisible: false, locale: Locale(identifier: "en")
            )?.text,
            "Information needed"
        )

        // A replayed event leaves one card.
        XCTAssertEqual(requested("s1", in: transcript).secretRequests.count, 1)
    }

    func testResolvedSecretShowsItsFinalState() {
        for status in [SecretRequestStatus.saved, .cancelled, .expired] {
            let transcript = applying(
                .secretResolved(id: "s1", status: status, entryRef: "vault_1"),
                at: now,
                to: requested("s1", in: running())
            )
            XCTAssertEqual(transcript.secretRequests[0].status, status)
            XCTAssertFalse(transcript.hasPendingSecretRequest)
            XCTAssertNil(transcript.pendingSecretRequest)
        }
    }

    func testDelayedExpiryKeepsTheOwnersSavedReceipt() throws {
        let saved = try JSONDecoder().decode(
            SecretRequest.self,
            from: Data(
                """
                {"id":"s1","run_id":"run","label":"Example password","reason":"To sign in",
                 "site":"example.com","kind":"password","status":"saved","entry_ref":null,
                 "created_at":"2026-12-16T00:00:00Z"}
                """.utf8
            )
        )
        let ended = applying(.done, at: now, to: requested("s1", in: running()))
        let expired = RunEvent.secretResolved(id: "s1", status: .expired, entryRef: nil)
        let expiryFirst = decidedSecret(saved, in: applying(expired, at: now, to: ended))
        let receiptFirst = applying(expired, at: now, to: decidedSecret(saved, in: ended))

        XCTAssertEqual(expiryFirst.secretRequests, receiptFirst.secretRequests)
        XCTAssertEqual(receiptFirst.secretRequests.first?.status, .saved)
        XCTAssertFalse(receiptFirst.isRunning)
    }

    func testSecretCardIsATimelineRowUnderItsMessage() {
        let transcript = requested("s1", in: running())
        let rows = chatTimelineRows(transcript)
        XCTAssertEqual(rows.count, 2)
        XCTAssertEqual(rows.last?.id, .secret("s1"))
    }

    func testTitleNamesTheSiteInBothLanguages() {
        XCTAssertEqual(
            secretTitleText(kind: .password, site: "example.com", locale: Locale(identifier: "tr")),
            "Max, example.com şifreni istiyor"
        )
        XCTAssertEqual(
            secretTitleText(kind: .password, site: "example.com", locale: Locale(identifier: "en")),
            "Max is asking for your example.com password"
        )
        XCTAssertEqual(
            secretTitleText(kind: .apiKey, site: "GitHub", locale: Locale(identifier: "tr")),
            "Max, GitHub API anahtarını istiyor"
        )
        XCTAssertEqual(
            secretTitleText(kind: .code, site: "banka.example", locale: Locale(identifier: "tr")),
            "Max, banka.example kodunu istiyor"
        )
    }

    func testSecretEventsDecodeFromTheWire() throws {
        let requestedJSON = Data(
            """
            {"type":"secret_requested","request_id":"s1","label":"Example password",
             "reason":"To sign in","site":"example.com","kind":"api_key"}
            """.utf8
        )
        let requestedEvent = try JSONDecoder().decode(RunEvent.self, from: requestedJSON)
        guard case .secretRequested(let event) = requestedEvent else {
            return XCTFail("expected secretRequested, got \(requestedEvent)")
        }
        XCTAssertEqual(event.kind, .apiKey)
        XCTAssertEqual(event.site, "example.com")

        let resolvedJSON = Data(
            """
            {"type":"secret_resolved","request_id":"s1","status":"saved",
             "entry_ref":"vault_1"}
            """.utf8
        )
        let resolvedEvent = try JSONDecoder().decode(RunEvent.self, from: resolvedJSON)
        XCTAssertEqual(
            resolvedEvent, .secretResolved(id: "s1", status: .saved, entryRef: "vault_1"))
    }

    func testSecretPushDecodesWithoutAValue() {
        let kind = pushKind(userInfo: [
            "kind": "secret_request",
            "request_id": "s1",
            "site": "example.com",
            "conversation_id": "c7",
        ])
        XCTAssertEqual(kind, .secretRequest(conversationID: "c7"))
    }

    func testSaveProofBindsTheCardNotTheValue() {
        let bytes = deviceProofCanonicalBytes(
            deviceID: 3,
            target: .secretRequest(id: "s1"),
            old: "pending",
            new: "saved",
            revision: nil,
            purpose: .secretSave,
            nonce: "nonce-1"
        )
        XCTAssertEqual(
            String(decoding: bytes, as: UTF8.self),
            "device-proof/v1\n3\nsecret_request:s1\npending\nsaved\nnone\nsecret_save\nnonce-1\n"
        )
    }
}
