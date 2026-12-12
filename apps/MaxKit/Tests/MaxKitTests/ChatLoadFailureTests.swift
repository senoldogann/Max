import Foundation
import XCTest
@testable import MaxKit

/// How a failed load or write of the open chat is sorted, and how
/// persistent reload failures are counted.
final class ChatLoadFailureTests: XCTestCase {

    func testNotFoundAndGoneMeanTheChatIsGone() {
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 404, body: "")), .gone)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 410, body: "")), .gone)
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

    func testAnotherAPIVersionNeedsAnUpdate() {
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.updateNeeded(body: "")), .updateNeeded)
        XCTAssertEqual(chatLoadFailure(for: MaxClientError.http(statusCode: 426, body: "")), .updateNeeded)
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
    }
}
