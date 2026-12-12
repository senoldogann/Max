#if os(macOS)
import Foundation
import SQLite3
import XCTest
@testable import MaxKit

/// A data directory in a temporary folder with real SQLite stores, for the rollback tests.
struct EngineRollbackFixture {
    let layout: EngineInstallLayout
    let backup: URL

    var root: URL { layout.root }
    var live: URL { EngineDatabaseSchema.store(in: layout.root) }
    func marker() throws -> EngineInstallMarker? { try layout.readInstallMarker() }

    /// A previous tree at build 1 (or none), a store at schema 15 backed up before the switch,
    /// the failed build 2 in place having migrated it to 16, and the rollback recorded.
    static func failedUpdate(previousTree: Bool, in test: XCTestCase, at now: Date) throws -> EngineRollbackFixture {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        test.addTeardownBlock { try FileManager.default.removeItem(at: root) }
        let layout = EngineInstallLayout(root: root)
        if previousTree {
            try layout.activate(stage(layout, build: "1"))
            try layout.finish()
        }
        try writeStore(EngineDatabaseSchema.store(in: root), version: 15, note: "before the update")
        let backup = try XCTUnwrap(EngineDatabaseBackup(root: root).save(oldVersion: layout.build, now: now))
        let candidate = try stage(layout, build: "2")
        try layout.recordDatabaseBackup(backup, in: candidate)
        let marker = EngineInstallMarker(
            build: "2", databaseVersion: 15, databaseBackup: backup.lastPathComponent, rollingBack: false
        )
        try layout.writeInstallMarker(marker)
        try layout.activate(candidate)
        try writeStore(EngineDatabaseSchema.store(in: root), version: 16, note: "written by the failed engine")
        try layout.writeInstallMarker(engineRollbackMarker(
            recorded: marker, failedBuild: "2", receiptBackup: layout.databaseBackupName
        ))
        return EngineRollbackFixture(layout: layout, backup: backup)
    }

    static func stage(_ layout: EngineInstallLayout, build: String) throws -> URL {
        let source = layout.root.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: source, withIntermediateDirectories: false)
        try layout.prepare(source, build: build)
        return source
    }

    /// Opens (or creates) a real store, adds a row and sets `user_version`; closed without a log.
    static func writeStore(_ url: URL, version: Int, note: String) throws {
        var connection: OpaquePointer?
        defer { sqlite3_close(connection) }
        guard sqlite3_open(url.path, &connection) == SQLITE_OK else { throw SQLiteFailure(message: "open \(url.path)") }
        let sql = "CREATE TABLE IF NOT EXISTS notes(text TEXT); INSERT INTO notes VALUES('\(note)'); "
            + "PRAGMA user_version = \(version);"
        guard sqlite3_exec(connection, sql, nil, nil, nil) == SQLITE_OK else {
            throw SQLiteFailure(message: String(cString: sqlite3_errmsg(connection)))
        }
    }

    func rollBack(at now: Date) throws -> EngineRollbackOutcome {
        try EngineRollback(layout: layout).run(now: now) { _ in }
    }

    /// The `notes` rows of the live store, in insertion order.
    func rows() throws -> [String] {
        try Self.rows(in: live)
    }

    static func rows(in store: URL) throws -> [String] {
        var connection: OpaquePointer?
        defer { sqlite3_close(connection) }
        guard sqlite3_open_v2(store.path, &connection, SQLITE_OPEN_READONLY, nil) == SQLITE_OK else {
            throw SQLiteFailure(message: "open \(store.path)")
        }
        var statement: OpaquePointer?
        defer { sqlite3_finalize(statement) }
        guard sqlite3_prepare_v2(connection, "SELECT text FROM notes ORDER BY rowid", -1, &statement, nil) == SQLITE_OK else {
            throw SQLiteFailure(message: String(cString: sqlite3_errmsg(connection)))
        }
        var rows: [String] = []
        while sqlite3_step(statement) == SQLITE_ROW {
            rows.append(String(cString: sqlite3_column_text(statement, 0)))
        }
        return rows
    }

    func liveVersion() throws -> Int? {
        try EngineDatabaseSchema.read(database: live)
    }

    /// The `database-replaced-*` folders in the data directory, sorted.
    func replacedFolders() throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: root.path)
            .filter { $0.hasPrefix("database-replaced-") }
            .sorted()
    }

    func resumePlan() throws -> EngineResumePlan {
        engineResumePlan(marker: try layout.readInstallMarker(), installedBuild: layout.build, treePending: layout.isPending)
    }

    /// Every path under the data directory with its contents, to show a repeat changed nothing.
    func snapshot() throws -> [String: Data] {
        var files: [String: Data] = [:]
        for path in try FileManager.default.subpathsOfDirectory(atPath: root.path) {
            let url = root.appendingPathComponent(path)
            let isFile = try url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true
            files[path] = try isFile ? Data(contentsOf: url) : Data()
        }
        return files
    }
}

struct SQLiteFailure: Error {
    let message: String
}
#endif
