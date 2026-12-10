import XCTest
@testable import MaxKit

/// The version handshake: one API version on both sides, and what a mismatch asks for.
final class ApiCompatibilityTests: XCTestCase {

    private func server(_ apiVersion: Int) -> VersionOut {
        VersionOut(apiVersion: apiVersion, engineVersion: "0.1.0")
    }

    func testSameApiVersionIsOk() {
        XCTAssertEqual(compatibility(server: server(2), client: .current), .ok)
    }

    func testV1AppWithV2EngineAsksForAnAppUpdate() {
        XCTAssertEqual(
            compatibility(server: server(2), client: ClientVersion(apiVersion: 1)),
            .updateApp
        )
    }

    func testCurrentAppWithV1EngineAsksForAMacUpdate() {
        XCTAssertEqual(
            compatibility(server: server(1), client: .current),
            .updateMac
        )
    }

    func testTheShippedVersionsMatchTheEngine() {
        // Pinned to API_VERSION in engine/src/maxd/api/app.py.
        XCTAssertEqual(ClientVersion.current.apiVersion, 2)
    }

    func testAnEngineManyVersionsAheadStillAsksForAnAppUpdate() {
        XCTAssertEqual(
            compatibility(server: server(7), client: ClientVersion(apiVersion: 3)),
            .updateApp
        )
    }

    func testAnEngineDecodesThePublishedVersionFields() throws {
        let json = Data(#"{"api_version":2,"engine_version":"0.1.0"}"#.utf8)
        let decoded = try JSONDecoder().decode(VersionOut.self, from: json)
        XCTAssertEqual(decoded, server(2))
        XCTAssertEqual(compatibility(server: decoded, client: .current), .ok)
    }
}
