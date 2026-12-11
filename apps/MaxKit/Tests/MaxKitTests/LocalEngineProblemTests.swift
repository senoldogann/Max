#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// The Mac app's not-running screen words its own connect failures for an
/// owner sitting at the Mac, never with the phone's "wake your Mac" copy.
final class LocalEngineProblemTests: XCTestCase {

    func testAMissingTokenMeansMaxHasNotStartedYet() {
        let url = URL(fileURLWithPath: "/tmp/local-device-token")
        XCTAssertEqual(localEngineProblem(for: LocalDeviceTokenError.missingFile(url)), .notStartedYet)
        XCTAssertEqual(localEngineProblem(for: LocalDeviceTokenError.emptyToken(url)), .notStartedYet)
    }

    func testNoAnswerOnLoopbackMeansNotAnswering() {
        XCTAssertEqual(localEngineProblem(for: URLError(.cannotConnectToHost)), .notAnswering)
        XCTAssertEqual(localEngineProblem(for: URLError(.timedOut)), .notAnswering)
        XCTAssertEqual(
            localEngineProblem(for: MaxClientError.http(statusCode: 503, body: "")), .notAnswering
        )
    }

    func testOtherFailuresKeepTheOwnerFacingSentence() {
        let error = MaxClientError.http(statusCode: 500, body: "Traceback")
        XCTAssertEqual(localEngineProblem(for: error), .other(ownerFacingErrorText(for: error)))
        XCTAssertFalse(localEngineProblem(for: error).text.contains("Traceback"))
    }

    func testTheMacSentencesHaveTurkishCopy() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "tr", withExtension: "lproj"))
        let turkish = try XCTUnwrap(Bundle(url: url))
        let english = [
            "Max hasn’t started on this Mac yet. Try again in a moment.",
            "Max isn’t answering on this Mac. Try again in a moment. If it keeps happening, quit Max and open it again.",
        ]
        for key in english {
            let translated = turkish.localizedString(forKey: key, value: nil, table: "Errors")
            XCTAssertNotEqual(translated, key, "missing Turkish for \(key)")
        }
    }
}
#endif
