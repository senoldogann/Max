import Foundation
import XCTest
@testable import MaxKit

final class DiagnosticArchiveBodyTests: XCTestCase {
    private func response(
        type: String = "application/zip", length: String = "8",
        cacheControl: String = "no-store", status: Int = 200
    ) throws -> HTTPURLResponse {
        try XCTUnwrap(HTTPURLResponse(
            url: URL(string: "https://fixture.invalid/v1/diagnostics/export")!,
            statusCode: status,
            httpVersion: "HTTP/1.1",
            headerFields: [
                "Content-Type": type, "Content-Length": length, "Cache-Control": cacheControl,
            ]
        ))
    }

    func testHeadersMustPromiseOneBoundedNonCacheableArchive() throws {
        XCTAssertEqual(try DiagnosticArchiveBody.declaredLength(response()), 8)
        XCTAssertThrowsError(try DiagnosticArchiveBody.declaredLength(response(type: "text/html")))
        XCTAssertThrowsError(try DiagnosticArchiveBody.declaredLength(response(length: "-1")))
        XCTAssertThrowsError(try DiagnosticArchiveBody.declaredLength(
            response(length: String(DiagnosticArchiveBody.maximumLength + 1))
        ))
        XCTAssertThrowsError(try DiagnosticArchiveBody.declaredLength(response(cacheControl: "public")))
        XCTAssertThrowsError(try DiagnosticArchiveBody.declaredLength(response(status: 206)))
    }

    func testDownloadChecksLengthAndSignatureWithoutUnpacking() throws {
        let body = Data([0x50, 0x4B, 0x03, 0x04, 1, 2, 3, 4])
        XCTAssertNoThrow(try DiagnosticArchiveBody.requireArchive(body, declaredLength: 8))
        XCTAssertThrowsError(try DiagnosticArchiveBody.requireArchive(body, declaredLength: 9))
        XCTAssertThrowsError(
            try DiagnosticArchiveBody.requireArchive(Data("not a zip".utf8), declaredLength: 9)
        )
    }

    func testReaderRejectsBytesBeyondTheLimit() async throws {
        let bytes = AsyncStream<UInt8> { continuation in
            for byte in [UInt8(1), 2, 3] {
                continuation.yield(byte)
            }
            continuation.finish()
        }
        do {
            _ = try await DiagnosticArchiveBody.collect(bytes, limit: 2)
            XCTFail("reader accepted data after its limit")
        } catch let error as MaxClientError {
            XCTAssertEqual(error, .invalidResponse)
        }
    }
}
