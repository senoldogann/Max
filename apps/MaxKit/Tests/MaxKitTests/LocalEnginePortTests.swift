#if os(macOS) || targetEnvironment(simulator)
import Foundation
import XCTest
@testable import MaxKit

/// Which maxd port the app talks to: the default, unless a test runner moved
/// it. A `MAX_PORT` left in the host environment must never move the
/// owner's app.
final class LocalEnginePortTests: XCTestCase {

    func testTheDefaultPortWithoutAnyVariable() {
        XCTAssertEqual(LocalEngine.port(environment: [:]), 8770)
        XCTAssertEqual(LocalEngine.baseURL(environment: [:]).absoluteString, "http://127.0.0.1:8770")
    }

    func testTestModeFollowsMaxPort() {
        let environment = ["MAX_TEST_MODE": "1", "MAX_PORT": " 18770\n"]
        XCTAssertEqual(LocalEngine.port(environment: environment), 18770)
        XCTAssertEqual(
            LocalEngine.baseURL(environment: environment).absoluteString, "http://127.0.0.1:18770"
        )
    }

    func testTestModeWithoutMaxPortKeepsTheDefault() {
        XCTAssertEqual(LocalEngine.port(environment: ["MAX_TEST_MODE": "1"]), 8770)
        XCTAssertEqual(LocalEngine.port(environment: ["MAX_TEST_MODE": "1", "MAX_PORT": ""]), 8770)
    }

    /// The leak this guards against: `launchctl setenv MAX_PORT …` on the
    /// host reaches every app the owner starts, and maxd is not there.
    func testMaxPortIsIgnoredOutsideTestMode() {
        for environment in [
            ["MAX_PORT": "18770"],
            ["MAX_TEST_MODE": "0", "MAX_PORT": "18770"],
            ["MAX_TEST_MODE": "true", "MAX_PORT": "18770"],
            ["MAX_PORT": "not a port"],
            ["MAX_PORT": "0"],
        ] {
            XCTAssertEqual(LocalEngine.port(environment: environment), 8770, "\(environment)")
        }
    }
}
#endif
