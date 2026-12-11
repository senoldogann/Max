import Foundation
import XCTest
@testable import MaxKit

/// The problem-report model, the connection mapping and the outbox
/// decision table: the pure parts, pinned without a network.
final class ReportTests: XCTestCase {

    // MARK: - reportConnection

    func testReportConnectionRootDecidesWhenNotUsable() {
        for chat in [ChatConnectionState.live, .lost, .staleToken, .updateNeeded(.app)] {
            XCTAssertEqual(reportConnection(root: .unavailable, chat: chat), .unavailable)
            XCTAssertEqual(reportConnection(root: .offline, chat: chat), .offline)
            XCTAssertEqual(reportConnection(root: .needsUpdate, chat: chat), .needsUpdate)
        }
        XCTAssertEqual(reportConnection(root: .unavailable, chat: nil), .unavailable)
        XCTAssertEqual(reportConnection(root: .offline, chat: nil), .offline)
        XCTAssertEqual(reportConnection(root: .needsUpdate, chat: nil), .needsUpdate)
    }

    func testReportConnectionUsableRootDefersToChat() {
        XCTAssertEqual(reportConnection(root: .usable, chat: .live), .live)
        XCTAssertEqual(reportConnection(root: .usable, chat: .lost), .lost)
        XCTAssertEqual(reportConnection(root: .usable, chat: .staleToken), .staleToken)
        XCTAssertEqual(
            reportConnection(root: .usable, chat: .updateNeeded(.mac)), .needsUpdate
        )
        XCTAssertEqual(reportConnection(root: .usable, chat: nil), .live)
    }

    // MARK: - reportDeviceModel

    func testReportDeviceModelPrefersTheSimulatedModel() {
        // On the Simulator the utsname machine is the host
        // architecture; the simulated model names the phone.
        XCTAssertEqual(
            reportDeviceModel(
                simulatorModelIdentifier: "iPhone18,2", machine: "arm64"
            ),
            "iPhone18,2"
        )
    }

    func testReportDeviceModelFallsBackToTheMachine() {
        XCTAssertEqual(
            reportDeviceModel(simulatorModelIdentifier: nil, machine: "iPhone17,1"),
            "iPhone17,1"
        )
        XCTAssertEqual(
            reportDeviceModel(simulatorModelIdentifier: "", machine: "iPhone17,1"),
            "iPhone17,1"
        )
        XCTAssertEqual(
            reportDeviceModel(simulatorModelIdentifier: nil, machine: ""),
            "unknown"
        )
    }

    // MARK: - Decision table

    func testOutboxActionDecisionTable() {
        for status in [200, 201, 204, 299] {
            XCTAssertEqual(outboxAction(for: .http(status: status)), .deleteEntry)
        }
        XCTAssertEqual(outboxAction(for: .networkError), .retryWithBackoff)
        for status in [429, 500, 503, 599] {
            XCTAssertEqual(outboxAction(for: .http(status: status)), .retryWithBackoff)
        }
        XCTAssertEqual(outboxAction(for: .http(status: 401)), .waitForRepair)
        XCTAssertEqual(outboxAction(for: .http(status: 404)), .needsMacUpdate)
        // 426 is a version mismatch, like 404: keep the entry and
        // retry once the API versions match, never failed forever.
        XCTAssertEqual(outboxAction(for: .http(status: 426)), .needsMacUpdate)
        XCTAssertEqual(outboxAction(for: .http(status: 507)), .storeFull)
        for status in [400, 409, 422, 499] {
            XCTAssertEqual(
                outboxAction(for: .http(status: status)), .failed(status: status)
            )
        }
    }

    func testReportRetryDelayDoublesToAnHour() {
        XCTAssertEqual(reportRetryDelay(attempt: 1), .seconds(30))
        XCTAssertEqual(reportRetryDelay(attempt: 2), .seconds(60))
        XCTAssertEqual(reportRetryDelay(attempt: 3), .seconds(120))
        XCTAssertEqual(reportRetryDelay(attempt: 8), .seconds(3600))
        XCTAssertEqual(reportRetryDelay(attempt: 20), .seconds(3600))
    }

    // MARK: - Fixture

    /// The one fixture both sides parse: the engine test reads the
    /// same file through `parse_report`, so the shapes cannot drift.
    func testSharedFixtureDecodesAndReencodes() throws {
        let fixture = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("Fixtures/problem-report.json")
        let report = try JSONDecoder().decode(
            ProblemReport.self, from: Data(contentsOf: fixture)
        )
        XCTAssertEqual(
            report.id.uuidString.lowercased(), "123e4567-e89b-42d3-a456-426614174000"
        )
        XCTAssertEqual(report.platform, .ios)
        XCTAssertEqual(report.connection, .lost)
        XCTAssertEqual(report.screen, "chat")
        XCTAssertEqual(report.events.count, 2)
        XCTAssertEqual(report.previousSessionEvents.count, 1)
        XCTAssertEqual(report.screenshotJPEG?.starts(with: [0xFF, 0xD8, 0xFF]), true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let reencoded = try JSONDecoder().decode(
            ProblemReport.self, from: encoder.encode(report)
        )
        XCTAssertEqual(reencoded, report)
    }

    // MARK: - Validation

    func testReportRejectsFieldsOutsideTheContract() throws {
        XCTAssertThrowsError(try makeReport(note: "")) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("note"))
        }
        XCTAssertThrowsError(try makeReport(note: String(repeating: "x", count: 4001))) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("note"))
        }
        for screen in ["", "Chat", "chat screen", "1chat", String(repeating: "a", count: 65)] {
            XCTAssertThrowsError(try makeReport(screen: screen), screen) {
                XCTAssertEqual($0 as? ProblemReportError, .invalidField("screen"))
            }
        }
        XCTAssertNoThrow(try makeReport(screen: "chat.live_browser2"))
        XCTAssertThrowsError(try makeReport(apiVersion: 0)) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("api_version"))
        }
        XCTAssertThrowsError(try makeReport(screenshotJPEG: Data("not a jpeg".utf8))) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("screenshot_jpeg"))
        }
        let notV4 = UUID(uuidString: "123e4567-e89b-12d3-a456-426614174000")!
        XCTAssertThrowsError(try makeReport(id: notV4)) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("id"))
        }
    }

    func testReportRejectsTooManyEvents() {
        let event = ReportEvent.screen(
            at: Date(timeIntervalSince1970: 0), screen: "chat"
        )
        XCTAssertThrowsError(
            try makeReport(events: Array(repeating: event, count: 201))
        ) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("events"))
        }
    }

    func testReportDecodingRefusesUnknownKeys() throws {
        let fixture = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("Fixtures/problem-report.json")
        var object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: fixture))
                as? [String: Any]
        )
        object["surprise"] = true
        let data = try JSONSerialization.data(withJSONObject: object)
        XCTAssertThrowsError(try JSONDecoder().decode(ProblemReport.self, from: data)) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("surprise"))
        }
    }

    func testReportNoteLengthCountsCodePoints() {
        // 2001 grapheme clusters, 4002 code points: the engine counts
        // code points, so this note is over its limit.
        let note = String(repeating: "e\u{301}", count: 2001)
        XCTAssertThrowsError(try makeReport(note: note)) {
            XCTAssertEqual($0 as? ProblemReportError, .invalidField("note"))
        }
    }

    func testReportRouteTemplateHidesTheReportID() {
        XCTAssertEqual(
            reportRouteTemplate(
                path: "v1/reports/123e4567-e89b-42d3-a456-426614174000"
            ),
            "v1/reports/{id}"
        )
    }

    // MARK: - Helpers

    private func makeReport(
        id: UUID,
        note: String,
        screen: String,
        apiVersion: Int,
        events: [ReportEvent],
        screenshotJPEG: Data?
    ) throws -> ProblemReport {
        try ProblemReport(
            id: id,
            createdAt: Date(timeIntervalSince1970: 1_766_000_000),
            note: note,
            platform: .macos,
            appVersion: "0.1.0",
            appBuild: "17",
            osVersion: "26.0",
            deviceModel: "Mac",
            apiVersion: apiVersion,
            connection: .live,
            screen: screen,
            conversationID: nil,
            events: events,
            previousSessionEvents: [],
            screenshotJPEG: screenshotJPEG
        )
    }

    private func makeReport(note: String) throws -> ProblemReport {
        try makeReport(
            id: UUID(), note: note, screen: "chat", apiVersion: 3,
            events: [], screenshotJPEG: nil
        )
    }

    private func makeReport(screen: String) throws -> ProblemReport {
        try makeReport(
            id: UUID(), note: "broken", screen: screen, apiVersion: 3,
            events: [], screenshotJPEG: nil
        )
    }

    private func makeReport(apiVersion: Int) throws -> ProblemReport {
        try makeReport(
            id: UUID(), note: "broken", screen: "chat",
            apiVersion: apiVersion, events: [], screenshotJPEG: nil
        )
    }

    private func makeReport(screenshotJPEG: Data?) throws -> ProblemReport {
        try makeReport(
            id: UUID(), note: "broken", screen: "chat", apiVersion: 3,
            events: [], screenshotJPEG: screenshotJPEG
        )
    }

    private func makeReport(id: UUID) throws -> ProblemReport {
        try makeReport(
            id: id, note: "broken", screen: "chat", apiVersion: 3,
            events: [], screenshotJPEG: nil
        )
    }

    private func makeReport(events: [ReportEvent]) throws -> ProblemReport {
        try makeReport(
            id: UUID(), note: "broken", screen: "chat", apiVersion: 3,
            events: events, screenshotJPEG: nil
        )
    }
}
