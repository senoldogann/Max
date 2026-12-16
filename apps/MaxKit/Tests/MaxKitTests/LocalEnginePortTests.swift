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

/// The screen tour's pinned connection screen (task 665): read only in
/// test mode, like `MAX_PORT`, so a variable left in the host environment
/// can never pin the owner's app on a fixture screen.
final class TourConnectionFixtureTests: XCTestCase {

    func testNoFixtureWithoutTheVariable() {
        XCTAssertNil(LocalEngine.tourConnectionFixture(environment: [:]))
        XCTAssertNil(LocalEngine.tourConnectionFixture(environment: ["MAX_TEST_MODE": "1"]))
        XCTAssertNil(
            LocalEngine.tourConnectionFixture(
                environment: ["MAX_TEST_MODE": "1", "MAX_TOUR_CONNECTION": "  "]
            )
        )
    }

    func testTestModeReadsEveryScreen() {
        for fixture in TourConnectionFixture.allCases {
            let environment = ["MAX_TEST_MODE": "1", "MAX_TOUR_CONNECTION": fixture.rawValue]
            XCTAssertEqual(LocalEngine.tourConnectionFixture(environment: environment), fixture)
        }
    }

    func testTheFixtureIsIgnoredOutsideTestMode() {
        for environment in [
            ["MAX_TOUR_CONNECTION": "not-running"],
            ["MAX_TEST_MODE": "0", "MAX_TOUR_CONNECTION": "starting"],
            ["MAX_TEST_MODE": "true", "MAX_TOUR_CONNECTION": "needs-update"],
        ] {
            XCTAssertNil(LocalEngine.tourConnectionFixture(environment: environment), "\(environment)")
        }
    }
}
#endif
