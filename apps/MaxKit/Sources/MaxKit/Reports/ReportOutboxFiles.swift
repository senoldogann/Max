import Foundation

/// The outbox on disk: one JSON report, its JPEG and its state
/// file per entry, under `Application Support/Reports`.
extension ReportOutbox {
    struct EntryMeta: Codable {
        var state: ReportOutboxEntryState
        var attempts: Int
        var nextAttemptAt: Date?
        /// Which write of this entry the state belongs to. Absent in
        /// entries written before generations existed; those load as
        /// generation 0 and are fenced against a missing state file.
        var generation: Int?
    }

    struct LoadedEntry {
        let id: UUID
        let report: ProblemReport?
        let state: ReportOutboxEntryState
        let attempts: Int
        let nextAttemptAt: Date?
        let generation: Int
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

    /// Writes one entry: the JPEG first, then the state, and the
    /// report JSON without the screenshot last, so the JSON is the
    /// commit point. A write that throws or crashes before it leaves
    /// only leftovers the next flush sweeps, never a queued report
    /// whose screenshot or state is missing, and the caller retrying
    /// the send cannot duplicate a report that already queued. Each
    /// write takes the next generation for the id, so a flush pass
    /// still holding the previous write cannot apply its outcome to
    /// this one. On iOS every file is `.complete` file protection and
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
        try writeProtected(
            try encoder.encode(
                EntryMeta(
                    state: .waiting, attempts: 0, nextAttemptAt: nil,
                    generation: nextGeneration(for: report.id)
                )
            ),
            to: metaURL(report.id)
        )
        // The commit point: only once this lands is the entry queued.
        try writeProtected(try encoder.encode(stored), to: reportURL(report.id))
    }

    /// Every entry on disk, oldest first, or nil when the directory
    /// cannot be read: unreadable is not empty, and no caller may
    /// read it as "nothing queued" or "everything delivered". A
    /// directory that does not exist yet is empty. A report file that
    /// does not decode stays as an `unreadable` entry; a state file
    /// that does not decode is logged and the entry waits again,
    /// which is safe because resubmitting the same report is
    /// idempotent. A JPEG or state file without its report JSON
    /// belongs to no entry and is swept at the start of a flush pass.
    func loadEntries() -> [LoadedEntry]? {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(
                at: directory, includingPropertiesForKeys: nil
            )
        } catch {
            if !FileManager.default.fileExists(atPath: directory.path) {
                return []
            }
            outboxLogger.warning(
                "Report outbox directory could not be read: \(error.localizedDescription, privacy: .public)"
            )
            return nil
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
                nextAttemptAt: nil, generation: 0
            )
        }
        let meta = loadMeta(id: id)
        return LoadedEntry(
            id: id, report: report, state: meta.state,
            attempts: meta.attempts, nextAttemptAt: meta.nextAttemptAt,
            generation: meta.generation ?? 0
        )
    }

    private func loadMeta(id: UUID) -> EntryMeta {
        guard FileManager.default.fileExists(atPath: metaURL(id).path) else {
            return EntryMeta(
                state: .waiting, attempts: 0, nextAttemptAt: nil, generation: nil
            )
        }
        do {
            return try JSONDecoder().decode(
                EntryMeta.self, from: Data(contentsOf: metaURL(id))
            )
        } catch {
            outboxLogger.warning(
                "Report entry \(id.uuidString, privacy: .public) state does not decode; it waits again: \(error.localizedDescription, privacy: .public)"
            )
            return EntryMeta(
                state: .waiting, attempts: 0, nextAttemptAt: nil, generation: nil
            )
        }
    }

    /// Whether the state file still belongs to the write this entry
    /// was loaded from. A newer write of the same id (a resend while
    /// a flush was in flight) supersedes it: the older pass must not
    /// delete the new entry or overwrite its state with its outcome.
    func isCurrentGeneration(_ entry: LoadedEntry) -> Bool {
        guard FileManager.default.fileExists(atPath: metaURL(entry.id).path)
        else {
            // No state file: only a legacy entry, loaded as
            // generation 0, still matches.
            return entry.generation == 0
        }
        let meta = loadMeta(id: entry.id)
        return (meta.generation ?? 0) == entry.generation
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

    /// Removes one delivered entry: the state file first, then the
    /// report JSON, then the screenshot. The report JSON is the commit
    /// point of the three, so a removal that fails stops the delete
    /// where it is: before the JSON the entry is whole again and the
    /// next pass replays it to a 200, after it the pass sweeps what is
    /// left.
    func delete(_ id: UUID) {
        for url in [metaURL(id), reportURL(id), screenshotURL(id)] {
            do {
                try remover.remove(url)
            } catch {
                outboxLogger.warning(
                    "Delivered report entry \(id.uuidString, privacy: .public) could not remove \(url.lastPathComponent, privacy: .public) and stays whole for the next pass: \(error.localizedDescription, privacy: .public)"
                )
                return
            }
        }
    }

    /// Removes the file of an entry that no longer exists: a screenshot
    /// or a state file whose report JSON is missing, left by a delete
    /// that stopped after the commit point or by a write that stopped
    /// before it. A flush pass runs it once, before it lists the
    /// entries, on the same actor as `write`, so no write is in
    /// progress here and such a file is always a leftover.
    func sweepLeftovers() {
        let files: [URL]
        do {
            files = try FileManager.default.contentsOfDirectory(
                at: directory, includingPropertiesForKeys: nil
            )
        } catch {
            if FileManager.default.fileExists(atPath: directory.path) {
                outboxLogger.warning(
                    "Report outbox leftovers could not be swept: \(error.localizedDescription, privacy: .public)"
                )
            }
            return
        }
        for file in files {
            guard let id = Self.leftoverOwner(of: file) else { continue }
            guard !FileManager.default.fileExists(atPath: reportURL(id).path)
            else { continue }
            do {
                try remover.remove(file)
            } catch {
                outboxLogger.warning(
                    "Leftover \(file.lastPathComponent, privacy: .public) of report entry \(id.uuidString, privacy: .public) could not be removed: \(error.localizedDescription, privacy: .public)"
                )
            }
        }
    }

    /// The report a screenshot or a state file belongs to. Nil for the
    /// report file itself, which is the entry, and for anything else in
    /// the directory.
    static func leftoverOwner(of file: URL) -> UUID? {
        let stem = file.deletingPathExtension().lastPathComponent
        let owner: String
        switch file.pathExtension {
        case "jpg":
            owner = stem
        case "json" where stem.hasSuffix(".outbox"):
            owner = String(stem.dropLast(".outbox".count))
        default:
            return nil
        }
        return UUID(uuidString: owner)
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
