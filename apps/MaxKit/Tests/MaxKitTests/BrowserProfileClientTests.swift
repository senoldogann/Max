import XCTest
@testable import MaxKit

/// Task 555: the Chrome sign-in import contract — the result the
/// Browser pane shows, the feature that gates it, and the engine's own
/// refusal words.
final class BrowserProfileClientTests: XCTestCase {

    func testImportResultDecodesTheEngineAnswer() throws {
        let json = """
            {"source_profile":"Default","readable_cookies":42,
             "local_storage_bytes":1024,
             "copied":[{"name":"Cookies","byte_size":2048}],
             "staging_left":null}
            """
        let result = try JSONDecoder().decode(ChromeImportResult.self, from: Data(json.utf8))
        XCTAssertEqual(result.sourceProfile, "Default")
        XCTAssertEqual(result.readableCookies, 42)
        XCTAssertEqual(result.localStorageBytes, 1024)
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
