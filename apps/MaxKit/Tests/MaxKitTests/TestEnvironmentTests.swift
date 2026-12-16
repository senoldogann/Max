#if os(macOS) || targetEnvironment(simulator)
import Foundation
import XCTest
@testable import MaxKit

/// The app's test-only environment variables follow one rule: read only with
/// `MAX_TEST_MODE=1`, and a number is ASCII digits only (task 382).
final class TestEnvironmentTests: XCTestCase {

    func testTheGateIsMaxTestModeOne() {
        XCTAssertTrue(TestEnvironment.isTestMode(["MAX_TEST_MODE": "1"]))
        XCTAssertTrue(TestEnvironment.isTestMode(["MAX_TEST_MODE": " 1\n"]))
        for environment in [
            [String: String](),
            ["MAX_TEST_MODE": ""],
            ["MAX_TEST_MODE": "0"],
            ["MAX_TEST_MODE": "true"],
            ["MAX_TEST_MODE": "yes"],
            ["MAX_TEST_MODE": "11"],
        ] {
            XCTAssertFalse(TestEnvironment.isTestMode(environment), "\(environment)")
        }
    }

    func testAValueIsReadOnlyInTestMode() {
        XCTAssertEqual(
            TestEnvironment.value("MAX_PORT", environment: ["MAX_TEST_MODE": "1", "MAX_PORT": " 18770\n"]),
            "18770"
        )
        XCTAssertEqual(
            TestEnvironment.value(
                "MAX_DATA_DIR", environment: ["MAX_TEST_MODE": "1", "MAX_DATA_DIR": "/tmp/max-test-data"]
            ),
            "/tmp/max-test-data"
        )
        XCTAssertNil(TestEnvironment.value("MAX_PORT", environment: ["MAX_PORT": "18770"]))
        XCTAssertNil(TestEnvironment.value("MAX_DATA_DIR", environment: ["MAX_DATA_DIR": "/tmp/max-test-data"]))
        XCTAssertNil(TestEnvironment.value("MAX_PORT", environment: ["MAX_TEST_MODE": "1", "MAX_PORT": "  "]))
        XCTAssertNil(TestEnvironment.value("MAX_PORT", environment: ["MAX_TEST_MODE": "1"]))
    }

    /// ASCII digits only, like maxd: Python's `int()` takes "1_000" and
    /// non-ASCII digits, Swift's `Int()` takes a sign; neither side accepts
    /// those now.
    func testNumbersAreASCIIDigitsOnly() {
        XCTAssertEqual(TestEnvironment.parseASCIIInteger("18770"), 18770)
        XCTAssertEqual(TestEnvironment.parseASCIIInteger("0"), 0)
        for raw in [
            "", " 18770", "18770\n", "1_000", "+18770", "-1",
            "\u{0661}\u{0662}\u{0663}", "\u{FF11}\u{FF18}\u{FF17}\u{FF17}\u{FF10}",
            "18770.0", "0x10", "abc",
        ] {
            XCTAssertNil(TestEnvironment.parseASCIIInteger(raw), raw)
        }
    }

    func testTheDataDirectoryIsMaxDataDirOnlyInTestMode() {
        let inTestMode = LocalDeviceToken.defaultDataDirectory(
            environment: ["MAX_TEST_MODE": "1", "MAX_DATA_DIR": "/tmp/max-test-data"]
        )
        XCTAssertEqual(inTestMode.path, "/tmp/max-test-data")
        // A host-wide leak must not move the owner's app off its data.
        let leaked = LocalDeviceToken.defaultDataDirectory(
            environment: ["MAX_DATA_DIR": "/tmp/leaked-host-value"]
        )
        XCTAssertNotEqual(leaked.path, "/tmp/leaked-host-value")
        #if os(macOS)
            let expected = FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/Max")
            XCTAssertEqual(leaked.path, expected.path)
        #endif
    }
}
#endif
