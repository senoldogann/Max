import Foundation
import XCTest
@testable import MaxKit

/// The engine cannot answer HTTP 426 on the live-view WebSocket, so a
/// version mismatch arrives as an `api_version_mismatch` message and a
/// 4426 close. Both must mean the same update-needed state as a 426.
final class LiveClientErrorTests: XCTestCase {

    func testVersionMismatchCloseIs4426() {
        XCTAssertTrue(LiveClient.isVersionMismatchClose(code: 4426))
        XCTAssertFalse(LiveClient.isVersionMismatchClose(code: 4401))
        XCTAssertFalse(LiveClient.isVersionMismatchClose(code: 4501))
        XCTAssertFalse(LiveClient.isVersionMismatchClose(code: 1000))
    }

    func testVersionMismatchMessageIsUpdateNeeded() {
        let error = LiveClient.error(
            forTextMessage: #"{"code":"api_version_mismatch","error":"update the app"}"#
        )
        XCTAssertEqual(error as? MaxClientError, .updateNeeded(body: "update the app"))
    }

    func testOtherCodedMessageStaysCodedError() {
        let error = LiveClient.error(
            forTextMessage: #"{"code":"screen_recording_required","error":"allow it"}"#
        )
        XCTAssertEqual(
            error as? LiveClientError,
            .codedError(code: "screen_recording_required", message: "allow it")
        )
    }

    func testPlainErrorMessageStaysServerError() {
        let error = LiveClient.error(forTextMessage: #"{"error":"boom"}"#)
        XCTAssertEqual(error as? LiveClientError, .serverError("boom"))
    }
}
