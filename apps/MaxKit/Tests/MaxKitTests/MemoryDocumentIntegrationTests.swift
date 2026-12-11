import Foundation
import XCTest
@testable import MaxKit

final class MemoryDocumentIntegrationTests: XCTestCase {
    /// Reads the real wire shape and exercises PUT through the conflict path,
    /// without writing to whichever maxd the environment points at.
    func testReadAndRejectStaleWriteAgainstMaxd() async throws {
        guard let rawURL = ProcessInfo.processInfo.environment["MAX_INTEGRATION_URL"],
            let url = URL(string: rawURL),
            let token = ProcessInfo.processInfo.environment["MAX_INTEGRATION_TOKEN"],
            !token.isEmpty
        else {
            throw XCTSkip("set MAX_INTEGRATION_URL and MAX_INTEGRATION_TOKEN to run")
        }
        let client = MaxClient(
            baseURL: url, deviceToken: token, session: .shared,
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let memory = try await client.readMemory(file: .memory)
        XCTAssertEqual(memory.bytes, memory.content.utf8.count)
        XCTAssertEqual(memory.budgetBytes, 16_384)
        let soul = try await client.readMemory(file: .soul)
        XCTAssertNil(soul.budgetBytes)

        // Not a digest: there is no file version it can identify.
        do {
            _ = try await client.writeMemory(file: .memory, content: "", baseSHA256: "stale")
            XCTFail("maxd accepted a stale write")
        } catch MaxClientError.http(let status, let body) {
            XCTAssertEqual(status, 409)
            XCTAssertTrue(body.contains(memory.sha256))
        }
    }
}
