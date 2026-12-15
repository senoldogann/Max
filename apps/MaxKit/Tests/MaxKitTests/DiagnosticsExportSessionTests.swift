import Foundation
import XCTest
@testable import MaxKit

final class DiagnosticsExportSessionTests: XCTestCase {
    @MainActor
    func testPreparingIsExplicitAndASecondTapDoesNotSendAgain() async {
        let engine = PendingArchive()
        let reportID = UUID()
        let session = DiagnosticsExportSession { try await engine.load($0) }
        XCTAssertEqual(session.state, .idle)

        let first = Task { await session.prepare(reportID: reportID) }
        await engine.waitUntilRequested()
        XCTAssertEqual(session.state, .preparing)
        await session.prepare(reportID: nil)
        let requests = await engine.requests
        XCTAssertEqual(requests, [reportID])

        let zip = Data([0x50, 0x4B, 0x03, 0x04])
        await engine.respond(zip)
        await first.value
        XCTAssertEqual(session.state, .ready(zip))
        session.clear()
        XCTAssertEqual(session.state, .idle)
    }

    @MainActor
    func testClosingDiscardsABodyThatArrivesLater() async {
        let engine = PendingArchive()
        let session = DiagnosticsExportSession { try await engine.load($0) }
        let prepare = Task { await session.prepare(reportID: nil) }
        await engine.waitUntilRequested()
        session.clear()
        await engine.respond(Data([0x50, 0x4B, 0x03, 0x04]))
        await prepare.value
        XCTAssertEqual(session.state, .idle)
    }

    @MainActor
    func testFailureUsesFixedReasonsNotServerText() {
        XCTAssertEqual(
            DiagnosticsExportSession.failure(for: URLError(.cannotConnectToHost)), .needsEngine
        )
        XCTAssertEqual(
            DiagnosticsExportSession.failure(for: MaxClientError.tailnetUnreachable), .needsEngine
        )
        let reasons: [(Int, DiagnosticsExportSession.Failure)] = [
            (404, .reportUnavailable), (409, .alreadyPreparing), (413, .tooLarge), (503, .unavailable),
        ]
        for (status, reason) in reasons {
            XCTAssertEqual(
                DiagnosticsExportSession.failure(for: MaxClientError.http(statusCode: status, body: "raw")),
                reason
            )
        }
    }
}

/// A fixture whose result is released by the test, even if its call cancelled.
private actor PendingArchive {
    private(set) var requests: [UUID?] = []
    private var waiting: CheckedContinuation<Void, Never>?
    private var completion: CheckedContinuation<Data, Never>?

    func load(_ reportID: UUID?) async throws -> Data {
        requests.append(reportID)
        return await withCheckedContinuation { handle in
            completion = handle
            waiting?.resume()
            waiting = nil
        }
    }

    func waitUntilRequested() async {
        if completion != nil { return }
        await withCheckedContinuation { waiting = $0 }
    }

    func respond(_ bytes: Data) {
        completion?.resume(returning: bytes)
        completion = nil
    }
}
