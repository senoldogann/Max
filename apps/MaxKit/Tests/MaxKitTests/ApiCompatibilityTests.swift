import XCTest
@testable import MaxKit

/// The version handshake: one API version on both sides, and what a mismatch asks for.
final class ApiCompatibilityTests: XCTestCase {

    private func server(_ apiVersion: Int) -> VersionOut {
        VersionOut(apiVersion: apiVersion, engineVersion: "0.1.0")
    }

    func testSameApiVersionIsOk() {
        XCTAssertEqual(compatibility(server: server(3), client: .current), .ok)
    }

    /// The client 3 table: an API 2 engine asks for a Mac update, API 3
    /// agrees, and an API 4 engine asks for an app update.
    func testClientThreeAgainstServerTwoThreeAndFour() {
        let client = ClientVersion(apiVersion: 3)
        XCTAssertEqual(compatibility(server: server(2), client: client), .updateMac)
        XCTAssertEqual(compatibility(server: server(3), client: client), .ok)
        XCTAssertEqual(compatibility(server: server(4), client: client), .updateApp)
        XCTAssertEqual(updateSide(compatibility(server: server(2), client: client)), .mac)
        XCTAssertNil(updateSide(compatibility(server: server(3), client: client)))
        XCTAssertEqual(updateSide(compatibility(server: server(4), client: client)), .app)
    }

    func testV1AppWithV2EngineAsksForAnAppUpdate() {
        XCTAssertEqual(
            compatibility(server: server(2), client: ClientVersion(apiVersion: 1)),
            .updateApp
        )
    }

    func testTheShippedVersionsMatchTheEngine() {
        // Pinned to API_VERSION in engine/src/maxd/api/app.py.
        XCTAssertEqual(ClientVersion.current.apiVersion, 3)
        XCTAssertEqual(ClientVersion.apiHeaderField, "X-Max-API")
        XCTAssertEqual(ClientVersion.current.apiHeaderValue, "3")
    }

    func testAnEngineManyVersionsAheadStillAsksForAnAppUpdate() {
        XCTAssertEqual(
            compatibility(server: server(7), client: ClientVersion(apiVersion: 3)),
            .updateApp
        )
    }

    func testAnEngineDecodesThePublishedVersionFields() throws {
        let json = Data(#"{"api_version":3,"engine_version":"0.1.0"}"#.utf8)
        let decoded = try JSONDecoder().decode(VersionOut.self, from: json)
        XCTAssertEqual(decoded, server(3))
        XCTAssertEqual(compatibility(server: decoded, client: .current), .ok)
    }

    func testVersionDecodesPushAvailability() throws {
        let off = Data(
            #"{"api_version":3,"engine_version":"0.1.0","push_available":false}"#.utf8
        )
        XCTAssertEqual(
            try JSONDecoder().decode(VersionOut.self, from: off).pushAvailable, false
        )
        let on = Data(
            #"{"api_version":3,"engine_version":"0.1.0","push_available":true}"#.utf8
        )
        XCTAssertEqual(
            try JSONDecoder().decode(VersionOut.self, from: on).pushAvailable, true
        )
        // An older engine never said: the phone keeps asking as before.
        let old = Data(#"{"api_version":3,"engine_version":"0.1.0"}"#.utf8)
        XCTAssertNil(try JSONDecoder().decode(VersionOut.self, from: old).pushAvailable)
    }
}
