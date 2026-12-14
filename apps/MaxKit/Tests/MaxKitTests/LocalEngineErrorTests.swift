import Foundation
import XCTest
@testable import MaxKit

/// The Mac's words for a failure talking to Max on the same Mac: never a
/// token path, a process name or a status code.
final class LocalEngineErrorTests: XCTestCase {

    private let notRunning = localEngineNotRunningText()

    func testAMissingTokenFileReadsAsNotRunningYet() {
        let url = URL(fileURLWithPath: "/tmp/Max/local-device-token")
        for error in [
            LocalDeviceTokenError.missingFile(url),
            .emptyToken(url),
            .unreadable(url, "permission denied"),
        ] {
            let text = localEngineErrorText(for: error)
            XCTAssertEqual(text, notRunning)
            XCTAssertFalse(text.contains("/tmp"), text)
        }
    }

    func testARefusedConnectionOrAStaleTokenReadsAsNotRunning() {
        XCTAssertEqual(localEngineErrorText(for: URLError(.cannotConnectToHost)), notRunning)
        XCTAssertEqual(
            localEngineErrorText(for: MaxClientError.http(statusCode: 502, body: "")), notRunning
        )
        XCTAssertEqual(localEngineErrorText(for: MaxClientError.deviceTokenRejected), notRunning)
    }

    func testOtherFailuresKeepTheSharedWords() {
        let unproven = MaxClientError.http(statusCode: 401, body: "{}")
        XCTAssertEqual(localEngineErrorText(for: unproven), ownerFacingErrorText(for: unproven))
        XCTAssertNotEqual(localEngineErrorText(for: unproven), notRunning)
        let failed = MaxClientError.http(statusCode: 500, body: "Traceback")
        XCTAssertEqual(localEngineErrorText(for: failed), ownerFacingErrorText(for: failed))
        XCTAssertEqual(
            localEngineErrorText(for: MaxClientError.invalidResponse),
            ownerFacingErrorText(for: MaxClientError.invalidResponse)
        )
    }

    func testTheSentenceReadsInBothLanguages() {
        XCTAssertEqual(
            errorsString("Max isn’t running right now. It starts again on its own; try again in a moment.", "en_US"),
            "Max isn’t running right now. It starts again on its own; try again in a moment."
        )
        XCTAssertEqual(
            errorsString("Max isn’t running right now. It starts again on its own; try again in a moment.", "tr"),
            "Max şu an çalışmıyor. Kendiliğinden yeniden başlar; biraz sonra tekrar dene."
        )
    }

    private func errorsString(_ key: String.LocalizationValue, _ locale: String) -> String {
        String(
            localized: LocalizedStringResource(
                key, table: "Errors", locale: Locale(identifier: locale), bundle: .module
            )
        )
    }
}
