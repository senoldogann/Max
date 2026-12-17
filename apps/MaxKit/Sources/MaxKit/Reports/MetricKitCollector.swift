import Foundation
import MetricKit
import os
private let metricKitLogger = Logger(subsystem: "dev.senoldogan.max", category: "MetricKit")
/// One MetricKit subscriber: maps payloads to typed summaries (never raw JSON,
/// call stacks or paths), keeps the newest 7 in `app-metrics.json` beside the
/// ReportOutbox files, and logs plus reports a damaged file as a `decode` event.
public final class MetricKitCollector: NSObject, MXMetricManagerSubscriber, @unchecked Sendable {
    public static let shared = MetricKitCollector()
    private let lock = NSLock()
    private let store: AppMetricStore?
    private var started = false
    override init() {
        store = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)
            .first.map { AppMetricStore(directory: ReportOutbox.directory(inApplicationSupport: $0)) }
        super.init()
    }
    public func start() {
        let first = lock.withLock {
            guard !started else { return false }
            started = true
            return true
        }
        if first { MXMetricManager.shared.add(self) }
    }
    public func metrics() async -> [AppMetric] {
        guard let store else { return [] }
        switch lock.withLock({ Result { try store.load() } }) {
        case .success(let metrics): return metrics
        case .failure(let error): await reportCorrupt(error); return []
        }
    }
    public func didReceive(_ payloads: [MXMetricPayload]) { persist(payloads.map(Self.metric)) }
    public func didReceive(_ payloads: [MXDiagnosticPayload]) { persist(payloads.flatMap(Self.diagnostics)) }
    private func persist(_ incoming: [AppMetric]) {
        guard let store else { return }
        lock.lock(); defer { lock.unlock() }
        var existing: [AppMetric] = []
        do { existing = try store.load() } catch {
            let error = error
            Task { await reportCorrupt(error) }
        }
        do { try store.save(AppMetric.newest(existing + incoming)) } catch {
            metricKitLogger.warning(
                "MetricKit summaries could not be saved: \(error.localizedDescription, privacy: .public)")
        }
    }
    private func reportCorrupt(_ error: Error) async {
        metricKitLogger.warning(
            "MetricKit summary file did not load: \(error.localizedDescription, privacy: .public)")
        await DiagnosticsLog.shared.record(
            .decode(at: .now, type: "MetricKitSummary", codingPath: AppMetricStore.fileName))
    }
    private static func metric(_ payload: MXMetricPayload) -> AppMetric {
        let launch = weighted(payload.applicationLaunchMetrics?.histogrammedTimeToFirstDraw)
        let hang = weighted(payload.applicationResponsivenessMetrics?.histogrammedApplicationHangTime)
        return AppMetric(metricFrom: payload.timeStampBegin, to: payload.timeStampEnd,
            launchMsMean: launch.count > 0 ? launch.sum / Double(launch.count) : nil,
            hangMsTotal: hang.count > 0 ? hang.sum : nil,
            cpuS: payload.cpuMetrics.map { $0.cumulativeCPUTime.converted(to: .seconds).value },
            peakMemoryMb: payload.memoryMetrics.map { $0.peakMemoryUsage.converted(to: .megabytes).value })
    }
    private static func diagnostics(_ payload: MXDiagnosticPayload) -> [AppMetric] {
        let at = payload.timeStampBegin
        var out = (payload.crashDiagnostics ?? []).map { crash in
            AppMetric(diagnosticAt: at, diagnostic: .crash, exceptionType: text(crash.exceptionType),
                exceptionCode: text(crash.exceptionCode), signal: text(crash.signal),
                terminationReason: text(crash.terminationReason))
        }
        out += (payload.hangDiagnostics ?? []).map { _ in diag(at, .hang) }
        out += (payload.cpuExceptionDiagnostics ?? []).map { _ in diag(at, .cpuException) }
        out += (payload.diskWriteExceptionDiagnostics ?? []).map { _ in diag(at, .diskWriteException) }
        #if os(iOS)
            out += (payload.appLaunchDiagnostics ?? []).map { _ in diag(at, .appLaunch) }
        #endif
        return out
    }
    private static func diag(_ at: Date, _ kind: AppMetric.DiagnosticKind) -> AppMetric {
        AppMetric(diagnosticAt: at, diagnostic: kind)
    }
    private static func weighted(_ histogram: MXHistogram<UnitDuration>?) -> (sum: Double, count: Int) {
        guard let histogram else { return (0, 0) }
        var sum = 0.0, count = 0
        for bucket in histogram.bucketEnumerator.compactMap({ $0 as? MXHistogramBucket<UnitDuration> }) {
            let start = bucket.bucketStart.converted(to: .milliseconds).value
            let end = bucket.bucketEnd.converted(to: .milliseconds).value
            sum += ((start + end) / 2) * Double(bucket.bucketCount); count += bucket.bucketCount
        }
        return (sum, count)
    }
    private static func text(_ value: Any?) -> String? {
        value.map { String(String(describing: $0).prefix(200)) }
    }
}
