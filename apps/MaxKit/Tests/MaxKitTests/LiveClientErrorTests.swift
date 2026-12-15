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
        // Task 500: the raw message is the body, so its flat
        // `api_version` reaches `updateNeededSide`; the engine's
        // sentence alone named this app even for an older engine.
        let text =
            #"{"code":"api_version_mismatch","error":"update the app","api_version":2}"#
        let error = LiveClient.error(forTextMessage: text)
        XCTAssertEqual(error as? MaxClientError, .updateNeeded(body: text))
        XCTAssertEqual(
            updateNeededSide(body: text, client: ClientVersion(apiVersion: 3)), .mac
        )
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

    /// The owner never reads a close code, a frame-format message or maxd's
    /// own error text: coded refusals name their cause, client and network
    /// failures read as everywhere else, anything else as a stopped view.
    func testStreamErrorsReadInTheOwnersWords() {
        let stopped = String(localized: "The live view stopped.", table: "Live", bundle: .module)
        XCTAssertEqual(liveStreamErrorText(for: LiveClientError.closed(code: 1006)), stopped)
        XCTAssertEqual(liveStreamErrorText(for: LiveClientError.serverError("boom")), stopped)
        XCTAssertEqual(liveStreamErrorText(for: LiveClientError.invalidMessage("x")), stopped)
        XCTAssertEqual(liveStreamErrorText(for: LiveFrameError.badMagic(3)), stopped)
        XCTAssertEqual(
            liveStreamErrorText(for: LiveClientError.codedError(code: "desktop_locked", message: "raw")),
            String(localized: "The Mac screen is locked. Unlock the Mac to see its desktop.", table: "Live", bundle: .module)
        )
        XCTAssertEqual(
            liveStreamErrorText(for: LiveClientError.codedError(code: "something_new", message: "raw")),
            String(localized: "The Mac desktop is unavailable right now.", table: "Live", bundle: .module)
        )
        XCTAssertEqual(liveStreamErrorText(for: LiveClientError.unauthorized), ownerFacingText(for: .notPaired))
        XCTAssertEqual(
            liveStreamErrorText(for: URLError(.cannotConnectToHost)), ownerFacingText(for: .macNotAnswering)
        )
    }

    func testPlainErrorMessageStaysServerError() {
        let error = LiveClient.error(forTextMessage: #"{"error":"boom"}"#)
        XCTAssertEqual(error as? LiveClientError, .serverError("boom"))
    }
}
