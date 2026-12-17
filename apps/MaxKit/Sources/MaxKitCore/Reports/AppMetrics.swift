import Foundation
/// One UTC report stamp: ISO 8601 with fractional seconds and a `Z`;
/// offsets other than UTC are refused, as the engine refuses them.
public struct UTCStamp: Codable, Equatable, Sendable {
    public let date: Date
    public init(_ date: Date) { self.date = date }
    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let text = try container.decode(String.self)
        guard (text.hasSuffix("Z") || text.hasSuffix("+00:00")), let date = parseISO8601Date(text)
        else { throw DecodingError.dataCorruptedError(in: container,
            debugDescription: "report stamp is not UTC") }
        self.date = date
    }
    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(iso8601UTCString(date))
    }
}
/// One typed MetricKit summary from `ReportBody.app_metrics` (task 838).
/// No raw payload JSON, call stacks or file paths enter this type.
public struct AppMetric: Codable, Equatable, Sendable {
    public enum Kind: String, Codable, Sendable { case metric, diagnostic }
    public enum DiagnosticKind: String, Codable, Sendable {
        case crash, hang
        case cpuException = "cpu_exception"
        case diskWriteException = "disk_write_exception"
        case appLaunch = "app_launch"
    }
    public let kind: Kind
    public let periodStart, periodEnd: UTCStamp?
    public let launchMsMean, hangMsTotal, cpuS, peakMemoryMb: Double?
    public let crashCount, hangCount, cpuExceptionCount, diskWriteExceptionCount: Int?
    public let at: UTCStamp?
    public let diagnostic: DiagnosticKind?
    public let exceptionType, exceptionCode, signal, terminationReason: String?
    public init(metricFrom: Date, to: Date, launchMsMean: Double? = nil,
        hangMsTotal: Double? = nil, cpuS: Double? = nil, peakMemoryMb: Double? = nil,
        crashCount: Int? = nil, hangCount: Int? = nil, cpuExceptionCount: Int? = nil,
        diskWriteExceptionCount: Int? = nil) {
        kind = .metric; periodStart = UTCStamp(metricFrom); periodEnd = UTCStamp(to)
        self.launchMsMean = launchMsMean; self.hangMsTotal = hangMsTotal
        self.cpuS = cpuS; self.peakMemoryMb = peakMemoryMb
        self.crashCount = crashCount; self.hangCount = hangCount
        self.cpuExceptionCount = cpuExceptionCount
        self.diskWriteExceptionCount = diskWriteExceptionCount
        at = nil; diagnostic = nil
        exceptionType = nil; exceptionCode = nil; signal = nil; terminationReason = nil
    }
    public init(diagnosticAt: Date, diagnostic: DiagnosticKind, exceptionType: String? = nil,
        exceptionCode: String? = nil, signal: String? = nil,
        terminationReason: String? = nil) {
        kind = .diagnostic; periodStart = nil; periodEnd = nil
        launchMsMean = nil; hangMsTotal = nil; cpuS = nil; peakMemoryMb = nil
        crashCount = nil; hangCount = nil; cpuExceptionCount = nil
        diskWriteExceptionCount = nil; at = UTCStamp(diagnosticAt); self.diagnostic = diagnostic
        self.exceptionType = exceptionType; self.exceptionCode = exceptionCode
        self.signal = signal; self.terminationReason = terminationReason
    }
    public var timestamp: Date { periodEnd?.date ?? at?.date ?? .distantPast }
    /// Required fields present, numbers finite and nonnegative, no field of
    /// the other kind set, and diagnostic text inside 200 characters.
    public var isWireValid: Bool {
        let doubles = [launchMsMean, hangMsTotal, cpuS, peakMemoryMb]
        let ints = [crashCount, hangCount, cpuExceptionCount, diskWriteExceptionCount]
        let texts = [exceptionType, exceptionCode, signal, terminationReason]
        let common = doubles.allSatisfy { ($0 ?? 0).isFinite && ($0 ?? 0) >= 0 }
            && ints.allSatisfy { ($0 ?? 0) >= 0 }
            && texts.allSatisfy { ($0 ?? "").unicodeScalars.count <= 200 }
        let metric = periodStart != nil && periodEnd != nil && at == nil
            && diagnostic == nil && texts.allSatisfy { $0 == nil }
        let diag = at != nil && self.diagnostic != nil && periodStart == nil
            && periodEnd == nil && doubles.allSatisfy { $0 == nil } && ints.allSatisfy { $0 == nil }
        return common && (kind == .metric ? metric : diag)
    }
    /// Newest first, at most `limit` entries, keeping input order on a tie.
    public static func newest(_ metrics: [AppMetric], limit: Int = 7) -> [AppMetric] {
        let sorted = metrics.enumerated().sorted {
            $0.element.timestamp == $1.element.timestamp
                ? $0.offset < $1.offset : $0.element.timestamp > $1.element.timestamp
        }
        return sorted.prefix(max(0, limit)).map { $0.element }
    }
    enum CodingKeys: String, CodingKey {
        case kind, at, diagnostic, signal
        case periodStart = "period_start", periodEnd = "period_end"
        case launchMsMean = "launch_ms_mean", hangMsTotal = "hang_ms_total"
        case cpuS = "cpu_s", peakMemoryMb = "peak_memory_mb"
        case crashCount = "crash_count", hangCount = "hang_count"
        case cpuExceptionCount = "cpu_exception_count"
        case diskWriteExceptionCount = "disk_write_exception_count"
        case exceptionType = "exception_type", exceptionCode = "exception_code"
        case terminationReason = "termination_reason"
    }
}
/// The file beside the ReportOutbox files that keeps the newest 7 MetricKit
/// summaries. Owner-only, and erased with `ReportOutbox` in privacy erase.
public struct AppMetricStore: Sendable {
    public static let fileName = "app-metrics.json"
    public let directory: URL
    public init(directory: URL) { self.directory = directory }
    public var fileURL: URL { directory.appendingPathComponent(Self.fileName) }
    public func load() throws -> [AppMetric] {
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return [] }
        return try JSONDecoder().decode([AppMetric].self, from: Data(contentsOf: fileURL))
    }
    public func save(_ metrics: [AppMetric]) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700])
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        let data = try encoder.encode(metrics)
        #if os(iOS)
            try data.write(to: fileURL, options: [.atomic, .completeFileProtection])
        #else
            try data.write(to: fileURL, options: .atomic)
        #endif
        try? FileManager.default.setAttributes([.posixPermissions: 0o600],
            ofItemAtPath: fileURL.path)
    }
}
