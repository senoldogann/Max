import Foundation
import XCTest
@testable import MaxKit

/// Shared setup for the outbox tests: a temporary outbox directory, a
/// client against the stub engine, and a report to send.
class ReportOutboxTestCase: XCTestCase {
    /// A fixed moment in the past. A backing-off entry's retry is
    /// measured from it, so it sleeps its full delay, and it ends with
    /// the outbox the test drops.
    let now = Date(timeIntervalSince1970: 1_766_000_000)

    override func setUp() {
        super.setUp()
        ReportEngine.statuses = []
        ReportEngine.requests = []
    }

    func makeDirectory() throws -> URL {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("report-outbox-\(UUID().uuidString)")
        addTeardownBlock {
            try? FileManager.default.removeItem(at: directory)
        }
        return directory
    }

    /// The names in an outbox directory, sorted.
    func contents(of directory: URL) throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: directory.path).sorted()
    }

    /// Lets the outbox act until the condition holds, or fails the test
    /// once the hang guard passes. For state that moves because a held
    /// answer was delivered on another thread: no sleeps.
    func until(
        _ description: String, _ condition: @Sendable () async -> Bool,
        file: StaticString = #filePath, line: UInt = #line
    ) async {
        let deadline = ContinuousClock.now.advanced(by: HeldRequests.hangGuard)
        while !(await condition()) {
            if ContinuousClock.now > deadline {
                XCTFail("Never reached: \(description)", file: file, line: line)
                return
            }
            await Task.yield()
        }
    }

    func makeClient() -> MaxClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ReportEngine.self]
        return MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
    }

    func makeReport(screenshot: Bool) throws -> ProblemReport {
        try ProblemReport(
            id: UUID(),
            createdAt: now,
            note: "The chat stopped answering.",
            platform: .ios,
            appVersion: "0.1.0",
            appBuild: "17",
            osVersion: "26.0",
            deviceModel: "iPhone18,2",
            apiVersion: 3,
            connection: .lost,
            screen: "chat",
            conversationID: nil,
            events: [],
            previousSessionEvents: [],
            screenshotJPEG: screenshot
                ? Data([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0xFF, 0xD9]) : nil
        )
    }
}
