import Foundation
import XCTest
@testable import MaxKit

/// What the app does with the engine's answer to the version call.
final class VersionHandshakeTests: XCTestCase {

    private func server(_ apiVersion: Int) -> VersionOut {
        VersionOut(apiVersion: apiVersion, engineVersion: "0.1.0")
    }

    func testACompatibleEngineGoesOnAsUsual() {
        XCTAssertEqual(versionHandshake(.success(server(ClientVersion.current.apiVersion))), .compatible)
    }

    func testANewerEngineAsksForThisAppToUpdate() {
        let app = ClientVersion.current.apiVersion
        XCTAssertEqual(
            versionHandshake(.success(server(app + 1))),
            .updateApp(engineApiVersion: app + 1, appApiVersion: app)
        )
    }

    func testAnOlderEngineAsksForMaxOnTheMacToUpdate() {
        let app = ClientVersion.current.apiVersion
        XCTAssertEqual(
            versionHandshake(.success(server(app - 1))),
            .updateMac(engineApiVersion: app - 1, appApiVersion: app)
        )
    }

    func testAnAnswerWithoutAVersionKeepsTheUsualBehaviour() {
        let json = Data(#"{"engine_version":"0.1.0"}"#.utf8)
        XCTAssertThrowsError(try JSONDecoder().decode(VersionOut.self, from: json)) { error in
            XCTAssertEqual(versionHandshake(.failure(error)), .unreadable)
        }
    }

    func testALostMacKeepsTheUsualBehaviour() {
        XCTAssertEqual(versionHandshake(.failure(URLError(.cannotConnectToHost))), .unreachable)
    }

    func testARefusedTokenKeepsTheUsualBehaviour() {
        let refused = MaxClientError.http(statusCode: 401, body: "no")
        XCTAssertEqual(versionHandshake(.failure(refused)), .unreadable)
    }
}
