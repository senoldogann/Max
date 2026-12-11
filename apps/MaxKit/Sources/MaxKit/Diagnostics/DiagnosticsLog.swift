import Foundation
import os

private let diagnosticsLogger = Logger(
    subsystem: "dev.senoldogan.max", category: "Diagnostics"
)

/// The diagnostics trail as one JSON file: the ring of the session that
/// wrote it last, read back at the next launch as the previous session's
/// events. A thin adapter: `ReportEvent` owns the format, this owns the
/// file. Writes are atomic, so a crash cannot leave a half-written trail.
public struct DiagnosticsSnapshotStore: Sendable {
    /// The one snapshot file's name.
    public static let fileName = "previous.json"

    private let fileURL: URL

    public init(directory: URL) {
        self.fileURL = directory.appendingPathComponent(Self.fileName)
    }

    /// The store in `Application Support/Diagnostics`, or nil when the
    /// system gives the app no Application Support directory.
    public static func inApplicationSupport() -> DiagnosticsSnapshotStore? {
        guard let support = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first else {
            return nil
        }
        return DiagnosticsSnapshotStore(
            directory: support.appendingPathComponent("Diagnostics", isDirectory: true)
        )
    }

    /// The stored events, or nil when no snapshot exists. A file that
    /// does not decode throws, so the caller can log and delete it rather
    /// than silently ignoring it.
    public func load() throws -> [ReportEvent]? {
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return nil }
        return try JSONDecoder().decode([ReportEvent].self, from: Data(contentsOf: fileURL))
    }

    /// Writes the ring atomically, creating its folder on the first save.
    public func save(_ events: [ReportEvent]) throws {
        try FileManager.default.createDirectory(
            at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        try encoder.encode(events).write(to: fileURL, options: .atomic)
    }

    /// Removes the snapshot, for a file that did not decode.
    public func delete() throws {
        try FileManager.default.removeItem(at: fileURL)
    }
}

/// The app's diagnostics trail: a ring of the last events, held by an
/// actor because the transport, the stream, the connection watch and the
/// roots all record into it from different tasks.
///
/// One log is shared by the whole app (`shared`), so a client made for a
/// notifier and the chat's client write the same trail a problem report
/// later reads. At creation the snapshot of the session before is read
/// once into `previousSessionEvents`; a snapshot that does not decode is
/// logged and deleted, never silently ignored. The ring is written back
/// on every connection transition, and the roots write it when the app
/// goes to the background (iOS) or terminates (Mac), so a crash still
/// leaves the trail of the session that crashed.
public actor DiagnosticsLog {
    /// The one trail of the running app, snapshotted under Application
    /// Support and capped at the engine's 200 events.
    public static let shared = DiagnosticsLog(
        snapshotStore: DiagnosticsSnapshotStore.inApplicationSupport(), limit: 200
    )

    private let snapshotStore: DiagnosticsSnapshotStore?
    private let limit: Int
    private var ring: [ReportEvent] = []
    /// The events the previous session left in the snapshot, oldest first.
    public private(set) var previousSessionEvents: [ReportEvent]

    public init(snapshotStore: DiagnosticsSnapshotStore?, limit: Int) {
        self.snapshotStore = snapshotStore
        self.limit = limit
        var previous: [ReportEvent] = []
        if let snapshotStore {
            do {
                previous = try snapshotStore.load() ?? []
            } catch {
                diagnosticsLogger.warning(
                    "Diagnostics snapshot did not decode and is deleted: \(error.localizedDescription, privacy: .public)"
                )
                do {
                    try snapshotStore.delete()
                } catch {
                    diagnosticsLogger.warning(
                        "Diagnostics snapshot could not be deleted: \(error.localizedDescription, privacy: .public)"
                    )
                }
            }
        }
        self.previousSessionEvents = Array(previous.map { $0.bounded() }.suffix(max(0, limit)))
    }

    /// Adds one event to the ring, cut to the engine's limits. A
    /// connection transition also writes the snapshot, because that is
    /// the moment a report about a lost engine is most likely to follow.
    public func record(_ event: ReportEvent) {
        ring = appending(event.bounded(), to: ring, limit: limit)
        if case .connection = event {
            writeSnapshot()
        }
    }

    /// The ring as it stands, oldest first.
    public func events() -> [ReportEvent] {
        ring
    }

    /// Writes the ring to the snapshot file. A failure is logged and the
    /// trail stays in memory; recording never fails the work it describes.
    public func writeSnapshot() {
        guard let snapshotStore else { return }
        do {
            try snapshotStore.save(ring)
        } catch {
            diagnosticsLogger.warning(
                "Diagnostics snapshot could not be written: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    /// Writes the snapshot and waits for it, bounded, for app
    /// termination: the process may exit before an unstructured task
    /// runs, so the Mac root calls this from the terminate notification.
    /// The actor's work needs no main thread, so waiting here cannot
    /// deadlock against it.
    public nonisolated func writeSnapshotAndWait(timeout: Duration) {
        let done = DispatchSemaphore(value: 0)
        Task {
            await writeSnapshot()
            done.signal()
        }
        let seconds = Double(timeout.components.seconds)
            + Double(timeout.components.attoseconds) / 1e18
        _ = done.wait(timeout: .now() + seconds)
    }
}
