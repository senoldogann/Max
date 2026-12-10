import Foundation
import XCTest
@testable import MaxKit

final class MaxClientErrorTests: XCTestCase {

    func testConnectionErrorForRefusedConnection() {
        XCTAssertTrue(isConnectionError(URLError(.cannotConnectToHost)))
    }

    func testConnectionErrorForLostConnection() {
        XCTAssertTrue(isConnectionError(URLError(.networkConnectionLost)))
    }

    func testConnectionErrorForNoInternet() {
        XCTAssertTrue(isConnectionError(URLError(.notConnectedToInternet)))
    }

    func testNotConnectionErrorForHTTPFailure() {
        XCTAssertFalse(isConnectionError(MaxClientError.http(statusCode: 500, body: "boom")))
    }

    func testNotConnectionErrorForDecodingFailure() {
        XCTAssertFalse(isConnectionError(MaxClientError.decodingFailed("bad json")))
    }

    func testNotConnectionErrorForGenericError() {
        struct OtherError: Error {}
        XCTAssertFalse(isConnectionError(OtherError()))
    }
}
