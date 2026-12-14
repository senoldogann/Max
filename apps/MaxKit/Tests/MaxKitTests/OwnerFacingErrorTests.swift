import Foundation
import XCTest
@testable import MaxKit

/// The table that turns engine, proxy and network failures into the owner's
/// words. A screen never shows a status code, a response body or a decoder
/// message; these tests pin that.
final class OwnerFacingErrorTests: XCTestCase {

    func testStatusCodesMapToMeanings() {
        let table: [(Int, OwnerFacingFailure)] = [
            (401, .other), (404, .notFound), (410, .notFound), (426, .updateNeeded),
            (408, .busy), (429, .busy), (502, .macNotAnswering), (503, .macNotAnswering),
            (504, .macNotAnswering), (500, .engineFailed), (507, .engineFailed),
            (400, .other), (409, .other), (422, .other),
        ]
        for (status, expected) in table {
            XCTAssertEqual(ownerFacingFailure(forStatus: status), expected, "HTTP \(status)")
        }
    }

    func testNetworkErrorsMapToMeanings() {
        let table: [(URLError.Code, OwnerFacingFailure)] = [
            (.notConnectedToInternet, .deviceOffline), (.dataNotAllowed, .deviceOffline),
            (.timedOut, .timedOut), (.cannotFindHost, .tailnetUnreachable),
            (.dnsLookupFailed, .tailnetUnreachable), (.cannotConnectToHost, .macNotAnswering),
            (.networkConnectionLost, .macNotAnswering),
        ]
        for (code, expected) in table {
            XCTAssertEqual(ownerFacingFailure(for: URLError(code)), expected, "\(code)")
        }
    }

    func testClientErrorsMapToMeanings() {
        XCTAssertEqual(ownerFacingFailure(for: MaxClientError.deviceTokenRejected), .notPaired)
        XCTAssertEqual(ownerFacingFailure(for: MaxClientError.http(statusCode: 401, body: "{}")), .other)
        XCTAssertEqual(
            ownerFacingFailure(for: MaxClientError.decodingFailed(detail: "x", codingPath: "a", typeName: "B")),
            .unreadableAnswer
        )
        XCTAssertEqual(ownerFacingFailure(for: MaxClientError.invalidResponse), .unreadableAnswer)
        XCTAssertEqual(ownerFacingFailure(for: MaxClientError.tailnetUnreachable), .tailnetUnreachable)
        XCTAssertEqual(
            ownerFacingFailure(for: MaxClientError.streamEndedEarly(runID: "r", lastEventID: nil)),
            .macNotAnswering
        )
    }

    func testTextNeverLeaksStatusOrBody() {
        let error = MaxClientError.http(statusCode: 502, body: "<html>Bad Gateway</html>")
        let text = ownerFacingErrorText(for: error)
        XCTAssertFalse(text.contains("502"))
        XCTAssertFalse(text.contains("maxd"))
        XCTAssertFalse(text.contains("Bad Gateway"))
        XCTAssertEqual(text, ownerFacingText(for: .macNotAnswering))
    }

    /// Task 390: a 426 from an old engine asks for a Mac update in the
    /// owner's words, not an app update; the body names the side.
    func testA426NamesTheSideToUpdate() {
        let oldEngine = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":2}}"#
        )
        XCTAssertEqual(
            ownerFacingErrorText(for: oldEngine), updateNeededMessage(side: .mac)
        )
        XCTAssertEqual(oldEngine.errorDescription, updateNeededMessage(side: .mac))
        let newEngine = MaxClientError.updateNeeded(
            body: #"{"detail":{"code":"api_version_mismatch","error":"x","api_version":4}}"#
        )
        XCTAssertEqual(
            ownerFacingErrorText(for: newEngine), updateNeededMessage(side: .app)
        )
    }

    func testOwnTypedErrorsKeepTheirWords() {
        struct Worded: LocalizedError {
            var errorDescription: String? { "Already worded for the owner." }
        }
        XCTAssertEqual(ownerFacingErrorText(for: Worded()), "Already worded for the owner.")
    }

    func testEveryMeaningHasTurkishCopy() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "tr", withExtension: "lproj"))
        let turkish = try XCTUnwrap(Bundle(url: url))
        let english = [
            "Max on your Mac isn't answering. Make sure your Mac is awake and Max is running, then try again.",
            "This device is offline. Connect to the internet, then try again.",
            "Something went wrong. Try again.",
        ]
        for key in english {
            let translated = turkish.localizedString(forKey: key, value: nil, table: "Errors")
            XCTAssertNotEqual(translated, key, "missing Turkish for \(key)")
        }
    }
}

/// Text styles the owner must read clear 4.5:1 on the background, in both
/// appearances; `textTertiary` is for placeholders only.
final class ReadableTextStyleTests: XCTestCase {
    func testEveryTextStyleOnTheBackgroundIsReadable() {
        let background = MaxTheme.ColorToken.background.pair
        for style in MaxTheme.TextStyle.allCases where style.colorToken != .cardText {
            let pair = style.colorToken.pair
            XCTAssertGreaterThanOrEqual(
                MaxContrast.ratio(pair.light, background.light), 4.5, "\(style) light")
            XCTAssertGreaterThanOrEqual(
                MaxContrast.ratio(pair.dark, background.dark), 4.5, "\(style) dark")
        }
    }
}
