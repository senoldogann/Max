import Foundation
import XCTest
@testable import MaxKitCore
final class AppMetricsTests: XCTestCase {
    private let start = Date(timeIntervalSince1970: 1_800_000_000)
    private func metric(ending seconds: TimeInterval) -> AppMetric {
        AppMetric(metricFrom: start, to: start.addingTimeInterval(seconds),
            launchMsMean: 420.5, hangMsTotal: 160, cpuS: 2.5, peakMemoryMb: 180.25)
    }
    func testTypedWireShapeRoundTripsWithoutRawPayload() throws {
        let data = try JSONEncoder().encode([
            metric(ending: 3600),
            AppMetric(diagnosticAt: start.addingTimeInterval(90), diagnostic: .crash,
                exceptionType: "EXC_BAD_ACCESS", exceptionCode: "1",
                signal: "SIGSEGV", terminationReason: "Namespace SIGNAL"),
        ])
        let rows = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [[String: Any]])
        XCTAssertEqual(rows[0]["kind"] as? String, "metric")
        XCTAssertEqual(rows[0]["period_start"] as? String, iso8601UTCString(start))
        XCTAssertEqual(rows[0]["peak_memory_mb"] as? Double, 180.25)
        XCTAssertEqual(rows[1]["kind"] as? String, "diagnostic")
        XCTAssertEqual(rows[1]["diagnostic"] as? String, "crash")
        XCTAssertNil(rows[1]["call_stack"])
        XCTAssertEqual(try JSONDecoder().decode([AppMetric].self, from: data).count, 2)
    }
    func testWireValidationRefusesNegativeAndMissingFields() throws {
        XCTAssertTrue(metric(ending: 3600).isWireValid)
        XCTAssertFalse(AppMetric(metricFrom: start, to: start, cpuS: -1).isWireValid)
        let missing = try JSONDecoder().decode(AppMetric.self, from: Data(#"{"kind":"metric"}"#.utf8))
        XCTAssertFalse(missing.isWireValid)
        XCTAssertFalse(AppMetric(diagnosticAt: start, diagnostic: .crash,
            exceptionType: String(repeating: "x", count: 201)).isWireValid)
    }
    func testNewestKeepsSevenNewestFirst() {
        let kept = AppMetric.newest((1...10).map { metric(ending: TimeInterval($0 * 60)) })
        XCTAssertEqual(kept.map(\.timestamp),
            (4...10).reversed().map { start.addingTimeInterval(TimeInterval($0 * 60)) })
    }
    func testStoreRoundTripIsPrivateAndCorruptFileThrows() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("metrics-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = AppMetricStore(directory: directory)
        try store.save([metric(ending: 3600)])
        XCTAssertEqual(try store.load().count, 1)
        XCTAssertEqual(try FileManager.default.attributesOfItem(
            atPath: store.fileURL.path)[.posixPermissions] as? Int, 0o600)
        try Data("damaged".utf8).write(to: store.fileURL)
        XCTAssertThrowsError(try store.load())
    }
    func testReportMetricsFeatureControlsTheGate() throws {
        let listed = try JSONDecoder().decode(VersionOut.self, from: Data(
            #"{"api_version":3,"engine_version":"0.1.0","features":["report_metrics"]}"#.utf8))
        let older = try JSONDecoder().decode(VersionOut.self, from: Data(
            #"{"api_version":3,"engine_version":"0.1.0","features":["library"]}"#.utf8))
        XCTAssertTrue(listed.supports(.reportMetrics)); XCTAssertFalse(older.supports(.reportMetrics))
    }
}
