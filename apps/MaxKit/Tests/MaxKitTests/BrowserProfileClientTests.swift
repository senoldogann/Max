import Foundation
import XCTest
@testable import MaxKit

/// Task 555: the Chrome sign-in import contract — the result the
/// Browser pane shows, the feature that gates it, and the engine's own
/// refusal words.
final class BrowserProfileClientTests: XCTestCase {

    func testImportResultDecodesTheEngineAnswer() throws {
        let json = """
            {"source_profile":"Default","readable_cookies":42,
             "copied":[{"name":"Cookies","byte_size":2048}],
             "staging_left":null}
            """
        let result = try JSONDecoder().decode(ChromeImportResult.self, from: Data(json.utf8))
        XCTAssertEqual(result.sourceProfile, "Default")
        XCTAssertEqual(result.readableCookies, 42)
        XCTAssertEqual(result.copied, [CopiedBrowserFile(name: "Cookies", byteSize: 2048)])
        XCTAssertNil(result.stagingLeft)
    }

    func testVersionSupportsTheChromeSignInImportFeature() throws {
        let json = """
            {"api_version":3,"engine_version":"1.0","engine_build":null,
             "chat_queue":true,"features":["chrome_sign_in_import"]}
            """
        let version = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
        XCTAssertTrue(version.supports(.chromeSignInImport))
        XCTAssertFalse(version.supports(.messageEdit))
    }

    /// Task 715, found reviewing the Chrome import timeouts: the
    /// engine counts the readable cookies for up to 120 seconds, a
    /// Keychain prompt waiting on the owner included, but the import
    /// POST carried the URL loading default of 60 seconds, so the
    /// app gave up on an import the engine was still finishing. The
    /// request must wait past the engine's bound.
    func testImportWaitsPastTheEnginesReadableCountBound() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }

        // Swift 6.3.3's region-based isolation checker cannot check the
        // static fixture read inside the Task closure; evaluate it first.
        let engine = Self.importingEngine
        let importing = Task {
            try await client.importChromeSignIns(engine: engine)
        }
        let arrived = await requests.next("POST /v1/browser/import-chrome")
        let held = try XCTUnwrap(arrived, "the import never reached maxd")
        XCTAssertEqual(held.timeoutInterval, 150)
        XCTAssertGreaterThan(held.timeoutInterval, 120)

        held.answer(
            """
            {"source_profile":"Default","readable_cookies":42,\
            "copied":[],"staging_left":null}
            """
        )
        let result = try await importing.value
        XCTAssertEqual(result.readableCookies, 42)
    }

    /// Task 715, same review: the sign-in window POST carried the
    /// same 60 second default while starting that Chrome can wait
    /// on the owner, so it gets the import's timeout too.
    func testSignInWindowWaitsAsLongAsTheImport() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }

        // Swift 6.3.3's region-based isolation checker cannot check the
        // static fixture read inside the Task closure; evaluate it first.
        let engine = Self.importingEngine
        let opening = Task {
            try await client.openSignInWindow(engine: engine)
        }
        let arrived = await requests.next("POST /v1/browser/sign-in-window")
        let held = try XCTUnwrap(arrived, "the sign-in window never reached maxd")
        XCTAssertEqual(held.timeoutInterval, 150)

        held.answer(#"{"opened":true,"reason":null}"#)
        let result = try await opening.value
        XCTAssertTrue(result.opened)
        XCTAssertNil(result.reason)
    }

    /// An engine that lists the Chrome sign-in import feature, as
    /// both calls require before they send anything.
    private static var importingEngine: VersionOut {
        var engine = VersionOut(apiVersion: 3, engineVersion: "0.1.0")
        engine.features = ["chrome_sign_in_import"]
        return engine
    }

    func testRefusalShowsTheEnginesOwnReason() {
        let body = """
            {"detail":{"code":"chrome_running",
             "error":"Chrome is running; quit Chrome before importing sign-ins"}}
            """
        let text = browserProfileErrorText(
            for: MaxClientError.http(statusCode: 409, body: body)
        )
        XCTAssertEqual(text, "Chrome is running; quit Chrome before importing sign-ins")
    }
}
