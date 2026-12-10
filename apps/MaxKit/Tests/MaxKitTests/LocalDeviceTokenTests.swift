#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

/// `LocalDeviceToken` against a throwaway directory standing in for the
/// engine's data directory.
final class LocalDeviceTokenTests: XCTestCase {

    private func makeDataDirectory(token: String?) throws -> URL {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        if let token {
            try token.write(
                to: directory.appendingPathComponent(LocalDeviceToken.fileName),
                atomically: true,
                encoding: .utf8
            )
        }
        return directory
    }

    func testReadsTokenTrimmingTrailingNewline() throws {
        let directory = try makeDataDirectory(token: "device-token-123\n")
        XCTAssertEqual(try LocalDeviceToken.read(dataDirectory: directory), "device-token-123")
    }

    func testMissingFileThrows() throws {
        let directory = try makeDataDirectory(token: nil)
        XCTAssertThrowsError(try LocalDeviceToken.read(dataDirectory: directory)) { error in
            guard case LocalDeviceTokenError.missingFile = error else {
                return XCTFail("expected missingFile, got \(error)")
            }
        }
    }

    func testEmptyFileThrows() throws {
        let directory = try makeDataDirectory(token: "\n")
        XCTAssertThrowsError(try LocalDeviceToken.read(dataDirectory: directory)) { error in
            guard case LocalDeviceTokenError.emptyToken = error else {
                return XCTFail("expected emptyToken, got \(error)")
            }
        }
    }
}
#endif
