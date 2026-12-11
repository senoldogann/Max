import Foundation

/// The outbox on disk: one JSON report, its JPEG and its state
/// file per entry, under `Application Support/Reports`.
extension ReportOutbox {
    struct EntryMeta: Codable {
        var state: ReportOutboxEntryState
        var attempts: Int
        var nextAttemptAt: Date?
    }

    struct LoadedEntry {
        let id: UUID
        let report: ProblemReport?
        let state: ReportOutboxEntryState
        let attempts: Int
        let nextAttemptAt: Date?
    }

    private func reportURL(_ id: UUID) -> URL {
        directory.appendingPathComponent("\(id.uuidString.lowercased()).json")
    }

    private func screenshotURL(_ id: UUID) -> URL {
        directory.appendingPathComponent("\(id.uuidString.lowercased()).jpg")
    }

    private func metaURL(_ id: UUID) -> URL {
        directory.appendingPathComponent("\(id.uuidString.lowercased()).outbox.json")
    }

    /// Writes one entry: the JPEG first, then the report JSON without
    /// the screenshot, then the state, so the JSON is the commit
    /// point and a crash cannot queue a report whose screenshot is
    /// missing. On iOS every file is `.complete` file protection and
    /// excluded from backup, as the report may hold a screenshot of
    /// whatever was on screen.
    func write(_ report: ProblemReport) throws {
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        try? FileManager.default.setAttributes(
            [.posixPermissions: 0o700], ofItemAtPath: directory.path
        )
        excludeFromBackup(directory)
        if let screenshot = report.screenshotJPEG {
            try writeProtected(screenshot, to: screenshotURL(report.id))
        } else if FileManager.default.fileExists(atPath: screenshotURL(report.id).path) {
            try FileManager.default.removeItem(at: screenshotURL(report.id))
        }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let stored = try report.withScreenshot(nil)
        try writeProtected(try encoder.encode(stored), to: reportURL(report.id))
        try writeProtected(
            try encoder.encode(
                EntryMeta(state: .waiting, attempts: 0, nextAttemptAt: nil)
            ),
            to: metaURL(report.id)
        )
    }

    /// Every entry on disk, oldest first. A report file that does not
    /// decode stays as an `unreadable` entry; a state file that does
    /// not decode is logged and the entry waits again, which is safe
    /// because resubmitting the same report is idempotent. A JPEG or
    /// state file without its report JSON is the remains of a send
    /// that crashed before queueing and is left where it is.
    func loadEntries() -> [LoadedEntry] {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(
                at: directory, includingPropertiesForKeys: nil
            )
        } catch {
            return []
        }
        var entries: [LoadedEntry] = []
        for file in files where file.pathExtension == "json" {
            guard let id = UUID(uuidString: file.deletingPathExtension().lastPathComponent)
            else {
                continue
            }
            entries.append(loadEntry(id: id))
        }
        return entries.sorted {
            ($0.report?.createdAt ?? .distantPast, $0.id.uuidString)
                < ($1.report?.createdAt ?? .distantPast, $1.id.uuidString)
        }
    }

    private func loadEntry(id: UUID) -> LoadedEntry {
        let report: ProblemReport?
        do {
            var decoded = try JSONDecoder().decode(
                ProblemReport.self, from: Data(contentsOf: reportURL(id))
            )
            if FileManager.default.fileExists(atPath: screenshotURL(id).path) {
                decoded = try decoded.withScreenshot(
                    Data(contentsOf: screenshotURL(id))
                )
            }
            report = decoded
        } catch {
            outboxLogger.warning(
                "Report entry \(id.uuidString, privacy: .public) does not decode and is kept: \(error.localizedDescription, privacy: .public)"
            )
            return LoadedEntry(
                id: id, report: nil, state: .unreadable, attempts: 0,
                nextAttemptAt: nil
            )
        }
        let meta = loadMeta(id: id)
        return LoadedEntry(
            id: id, report: report, state: meta.state,
            attempts: meta.attempts, nextAttemptAt: meta.nextAttemptAt
        )
    }

    private func loadMeta(id: UUID) -> EntryMeta {
        guard FileManager.default.fileExists(atPath: metaURL(id).path) else {
            return EntryMeta(state: .waiting, attempts: 0, nextAttemptAt: nil)
        }
        do {
            return try JSONDecoder().decode(
                EntryMeta.self, from: Data(contentsOf: metaURL(id))
            )
        } catch {
            outboxLogger.warning(
                "Report entry \(id.uuidString, privacy: .public) state does not decode; it waits again: \(error.localizedDescription, privacy: .public)"
            )
            return EntryMeta(state: .waiting, attempts: 0, nextAttemptAt: nil)
        }
    }

    func saveMeta(_ meta: EntryMeta, for id: UUID) {
        do {
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.sortedKeys]
            try writeProtected(try encoder.encode(meta), to: metaURL(id))
        } catch {
            outboxLogger.warning(
                "Report entry \(id.uuidString, privacy: .public) state could not be written: \(error.localizedDescription, privacy: .public)"
            )
        }
    }

    func delete(_ id: UUID) {
        for url in [reportURL(id), screenshotURL(id), metaURL(id)] {
            do {
                try FileManager.default.removeItem(at: url)
            } catch let error as CocoaError where error.code == .fileNoSuchFile {
                continue
            } catch {
                outboxLogger.warning(
                    "Delivered report entry \(id.uuidString, privacy: .public) could not be deleted and will be resent: \(error.localizedDescription, privacy: .public)"
                )
            }
        }
    }

    private func writeProtected(_ data: Data, to url: URL) throws {
        #if os(iOS)
            try data.write(to: url, options: [.atomic, .completeFileProtection])
        #else
            try data.write(to: url, options: .atomic)
        #endif
        try? FileManager.default.setAttributes(
            [.posixPermissions: 0o600], ofItemAtPath: url.path
        )
        excludeFromBackup(url)
    }

    private func excludeFromBackup(_ url: URL) {
        var url = url
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
    }
}
