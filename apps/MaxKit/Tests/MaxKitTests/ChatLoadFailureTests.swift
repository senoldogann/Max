import Foundation
import XCTest
@testable import MaxKit

/// How a failed load or write of the open chat is sorted, and how
/// persistent reload failures are counted.
final class ChatLoadFailureTests: XCTestCase {

    func testMaxdsNotFoundForAConversationMeansTheChatIsGone() {
        let body = #"{"detail":"conversation not found"}"#
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 404, body: body)), .gone)
    }

    /// Review of PR 325, finding 3: a 404 that is not maxd's answer for a
    /// missing conversation, such as FastAPI's answer for a route an older
    /// engine does not have, or a proxy's, is not a deletion.
    func testAnyOtherNotFoundIsPersistent() {
        for body in [#"{"detail":"Not Found"}"#, "", "<html>404</html>", #"{"detail":"Goal not found"}"#] {
            XCTAssertEqual(
                chatLoadFailure(for: MaxClientError.http(statusCode: 404, body: body)), .persistent, body
            )
        }
        let gone = #"{"detail":"conversation not found"}"#
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 410, body: gone)), .persistent)
    }

    func testConnectionErrorsTimeOutsAndAStoppingEngineAreTransient() {
        XCTAssertEqual(chatLoadFailure(for: URLError(.notConnectedToInternet)), .transient)
        XCTAssertEqual(chatLoadFailure(for: URLError(.timedOut)), .transient)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.tailnetUnreachable), .transient)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 502, body: "")), .transient)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 503, body: "")), .transient)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 504, body: "")), .transient)
    }

    func testARejectedTokenIsUnauthorized() {
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 401, body: "")), .unauthorized)
    }

    /// Task 390 round 2: the side the 426 body names travels with the
    /// failure, for both shapes, instead of the app side being
    /// hardcoded where the reload applies it.
    func testAnotherAPIVersionNeedsAnUpdate() {
        let oldEngine =
            #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":2}}"#
        let newEngine =
            #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":4}}"#
        XCTAssertEqual(
            chatLoadFailure(for: MaxClientError.updateNeeded(body: oldEngine)),
            .updateNeeded(.mac)
        )
        XCTAssertEqual(
            chatLoadFailure(
                for: MaxClientError.http(statusCode: 426, body: oldEngine)
            ),
            .updateNeeded(.mac)
        )
        XCTAssertEqual(
            chatLoadFailure(for: MaxClientError.updateNeeded(body: newEngine)),
            .updateNeeded(.app)
        )
        XCTAssertEqual(
            chatLoadFailure(
                for: MaxClientError.http(statusCode: 426, body: newEngine)
            ),
            .updateNeeded(.app)
        )
        XCTAssertEqual(
            chatLoadFailure(for: MaxClientError.updateNeeded(body: "")),
            .updateNeeded(.app)
        )
    }

    func testOtherAnswersAndUndecodableBodiesArePersistent() {
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 500, body: "")), .persistent)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 409, body: "")), .persistent)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 403, body: "")), .persistent)
        XCTAssertEqual(
            chatLoadFailure(for: MaxClientError.decodingFailed(detail: "x", codingPath: "", typeName: "")),
            .persistent
        )
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.invalidResponse), .persistent)
        XCTAssertEqual(chatLoadFailure(for: CocoaError(.coderReadCorrupt)), .persistent)
    }

    func testFailuresCountPerChat() {
        let first = countingReloadFailure(nil, conversationID: "A")
        XCTAssertEqual(first, ChatReloadFailures(conversationID: "A", count: 1))
        let second = countingReloadFailure(first, conversationID: "A")
        XCTAssertEqual(second, ChatReloadFailures(conversationID: "A", count: 2))
        XCTAssertEqual(
            countingReloadFailure(second, conversationID: "B"),
            ChatReloadFailures(conversationID: "B", count: 1)
        )
    }

    func testTheDeletedChatNoticeReadsInTurkish() {
        let resource = LocalizedStringResource(
            "This chat was deleted on another device.", locale: Locale(identifier: "tr"), bundle: .module
        )
        XCTAssertEqual(String(localized: resource), "Bu sohbet başka bir cihazda silindi.")
        let withText = LocalizedStringResource(
            "This chat was deleted on another device. Your unsent text is in the message field.",
            locale: Locale(identifier: "tr"), bundle: .module
        )
        XCTAssertEqual(
            String(localized: withText), "Bu sohbet başka bir cihazda silindi. Gönderilmemiş metnin mesaj alanında."
        )
    }
}
