import Foundation
import SQLite3

/// The problem reports the test maxd has stored, read from its data
/// directory. There is no HTTP read endpoint for reports, so the UI
/// tests prove a report arrived the way the local CLI does: the
/// `problem_reports` table in `<dataDirectory>/maxd.sqlite3`, whose
/// `body_json` carries the note. The `reports/` directory beside it
/// holds only screenshots. The runner already reads files from the
/// data directory (`PolicyAPI` reads the local device token), so
/// this needs no endpoint and no subprocess.
///
/// Agreed with the Mac report test (tasks 170/171): one shared
/// helper, `awaitStoredNote(_:dataDirectory:timeout:screen:)`, and each test polls it
/// for its own unique note.
enum ReportStore {
    enum Failure: Error {
        case sqlite(String)
        case notStored(String)
        case wrongScreen(expected: String, actual: String?)
    }

    /// The note of every stored report, oldest first.
    ///
    /// Opened read-only with a busy timeout: a report maxd just
    /// committed may still live in the WAL, which a read-only open
    /// reads. maxd closes its connections between requests, and the
    /// last close checkpoints the WAL into the main file and removes
    /// it; a read-only open of the WAL-mode store then fails, because
    /// it may not create the WAL itself (the Mac runner cannot write
    /// into the data directory at all). Without a WAL the main file
    /// holds every commit, so the store is then read as `immutable`.
    private static func storedReports(dataDirectory: String) throws -> [Body] {
        let store = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("maxd.sqlite3")
        do {
            return try reports(in: store.absoluteString + "?mode=ro")
        } catch Failure.sqlite(let message)
            where !FileManager.default.fileExists(atPath: store.path + "-wal")
        {
            do {
                return try reports(in: store.absoluteString + "?immutable=1")
            } catch Failure.sqlite(let immutableMessage) {
                throw Failure.sqlite("\(message); immutable: \(immutableMessage)")
            }
        }
    }

    /// The report fields in the store a SQLite `file:` URI names.
    private static func reports(in uri: String) throws -> [Body] {
        var database: OpaquePointer?
        guard sqlite3_open_v2(uri, &database, SQLITE_OPEN_READONLY | SQLITE_OPEN_URI, nil)
            == SQLITE_OK, let database
        else {
            let message = database.map { String(cString: sqlite3_errmsg($0)) }
                ?? "could not open \(uri)"
            if let database { sqlite3_close(database) }
            throw Failure.sqlite(message)
        }
        defer { sqlite3_close(database) }
        sqlite3_busy_timeout(database, 5000)

        var statement: OpaquePointer?
        guard sqlite3_prepare_v2(
            database,
            "SELECT body_json FROM problem_reports ORDER BY received_at",
            -1, &statement, nil
        ) == SQLITE_OK, let statement else {
            throw Failure.sqlite(String(cString: sqlite3_errmsg(database)))
        }
        defer { sqlite3_finalize(statement) }

        var reports: [Body] = []
        while sqlite3_step(statement) == SQLITE_ROW {
            guard let text = sqlite3_column_text(statement, 0) else { continue }
            let body = Data(String(cString: text).utf8)
            if let decoded = try? JSONDecoder().decode(Body.self, from: body) {
                reports.append(decoded)
            }
        }
        return reports
    }

    /// Waits until maxd has stored a report with `note`, polling
    /// the store instead of sleeping a fixed time. A store that
    /// cannot be read yet (no database, no table) counts as empty
    /// until the deadline, so a slow first write only makes the
    /// wait longer.
    static func awaitStoredNote(
        _ note: String, dataDirectory: String, timeout: TimeInterval, screen: String? = nil
    ) async throws {
        let deadline = Date().addingTimeInterval(timeout)
        var stored: [Body] = []
        while Date() < deadline {
            stored = (try? storedReports(dataDirectory: dataDirectory)) ?? []
            if let report = stored.first(where: { $0.note == note }) {
                if let screen, report.screen != screen {
                    throw Failure.wrongScreen(expected: screen, actual: report.screen)
                }
                return
            }
            try await Task.sleep(for: .milliseconds(250))
        }
        throw Failure.notStored(
            "maxd never stored a report with note '\(note)' "
                + "within \(Int(timeout)) s; the stored notes are \(stored.map(\.note))"
        )
    }

    /// The report content used by the UI assertions.
    private struct Body: Decodable {
        let note: String
        let screen: String?
    }
}
