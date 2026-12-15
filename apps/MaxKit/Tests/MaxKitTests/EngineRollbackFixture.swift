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
        let layout = try dataDirectory(previousTree: previousTree, in: test)
        try writeStore(EngineDatabaseSchema.store(in: layout.root), version: 15, note: "before the update")
        let backup = try XCTUnwrap(EngineDatabaseBackup(root: layout.root).save(oldVersion: layout.build, now: now))
        return try switchAndFail(layout, backup: backup)
    }

    /// As `failedUpdate` with a previous tree, but the store before the update is in WAL mode and
    /// the backup is taken while a writer still holds it open (a backup taken after maxd was
    /// killed): its row lives only in the committed, not checkpointed frames of the backup's
    /// `-wal`. The failed engine closes cleanly, so the live set it leaves has no `-wal`.
    /// With `blockedPolicy` the store also holds the engine's `permission_policy` table
    /// (migrations.py) checkpointed at `inherit`, then tightened to a payment `block` that
    /// lives only in the `-wal` when the backup is taken (task 394): a restore that drops
    /// the log silently loosens the policy back to `inherit`.
    static func failedUpdateFromALiveLog(
        in test: XCTestCase, at now: Date, blockedPolicy: Bool = false
    ) throws -> EngineRollbackFixture {
        let layout = try dataDirectory(previousTree: true, in: test)
        let store = EngineDatabaseSchema.store(in: layout.root)
        var writer: OpaquePointer?
        guard sqlite3_open(store.path, &writer) == SQLITE_OK else { throw SQLiteFailure(message: "open \(store.path)") }
        var sql = "PRAGMA journal_mode = WAL; PRAGMA wal_autocheckpoint = 0; CREATE TABLE notes(text TEXT); "
            + "INSERT INTO notes VALUES('before the update'); PRAGMA user_version = 15;"
        if blockedPolicy {
            sql += " CREATE TABLE permission_policy ("
                + "id INTEGER PRIMARY KEY CHECK (id = 1),"
                + "revision INTEGER NOT NULL CHECK (revision >= 1),"
                + "\"web_browsing\" TEXT NOT NULL CHECK (\"web_browsing\" IN ('inherit', 'allow', 'ask', 'block')),"
                + "\"desktop_control\" TEXT NOT NULL CHECK (\"desktop_control\" IN ('inherit', 'allow', 'ask', 'block')),"
                + "\"memory\" TEXT NOT NULL CHECK (\"memory\" IN ('inherit', 'allow', 'ask', 'block')),"
                + "\"payment\" TEXT NOT NULL CHECK (\"payment\" IN ('inherit', 'allow', 'ask', 'block')),"
                + "\"send\" TEXT NOT NULL CHECK (\"send\" IN ('inherit', 'allow', 'ask', 'block')),"
                + "\"delete\" TEXT NOT NULL CHECK (\"delete\" IN ('inherit', 'allow', 'ask', 'block')),"
                + "\"system_settings\" TEXT NOT NULL CHECK (\"system_settings\" IN ('inherit', 'allow', 'ask', 'block')));"
                + " INSERT INTO permission_policy VALUES (1, 1, 'inherit', 'inherit', 'inherit',"
                + " 'inherit', 'inherit', 'inherit', 'inherit');"
                + " PRAGMA wal_checkpoint(TRUNCATE);"
                + " UPDATE permission_policy SET \"payment\" = 'block', revision = 2 WHERE id = 1;"
        }
        let backup: URL
        do {
            guard sqlite3_exec(writer, sql, nil, nil, nil) == SQLITE_OK else {
                throw SQLiteFailure(message: String(cString: sqlite3_errmsg(writer)))
            }
            backup = try XCTUnwrap(EngineDatabaseBackup(root: layout.root).save(oldVersion: layout.build, now: now))
        } catch {
            sqlite3_close(writer)
            throw error
        }
        sqlite3_close(writer)
        XCTAssertGreaterThan(try Data(contentsOf: URL(fileURLWithPath: backup.path + "-wal")).count, 0)
        XCTAssertTrue(FileManager.default.fileExists(atPath: backup.path + "-shm"))
        return try switchAndFail(layout, backup: backup)
    }

    private static func dataDirectory(previousTree: Bool, in test: XCTestCase) throws -> EngineInstallLayout {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        test.addTeardownBlock { try FileManager.default.removeItem(at: root) }
        let layout = EngineInstallLayout(root: root)
        if previousTree {
            try layout.activate(stage(layout, build: "1"))
            try layout.finish()
        }
        return layout
    }

    /// Build 2 switched in with its marker, migrates the store to 16, and its verdict fails.
    private static func switchAndFail(_ layout: EngineInstallLayout, backup: URL) throws -> EngineRollbackFixture {
        let candidate = try stage(layout, build: "2")
        try layout.recordDatabaseBackup(backup, in: candidate)
        let marker = EngineInstallMarker(
            build: "2", databaseVersion: 15, databaseBackup: backup.lastPathComponent, rollingBack: false
        )
        try layout.writeInstallMarker(marker)
        try layout.activate(candidate)
        try writeStore(EngineDatabaseSchema.store(in: layout.root), version: 16, note: "written by the failed engine")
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

    /// The `notes` rows of the live store, in insertion order. Opened read-write after every byte
    /// check, because a read-only connection cannot open a WAL store without its `-shm`.
    func rows() throws -> [String] {
        try Self.rows(in: live)
    }

    static func rows(in store: URL) throws -> [String] {
        var connection: OpaquePointer?
        defer { sqlite3_close(connection) }
        guard sqlite3_open_v2(store.path, &connection, SQLITE_OPEN_READWRITE, nil) == SQLITE_OK else {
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

    /// The `permission_policy` row of a store as text, column by column. Opened read-write,
    /// so call it only after every byte check on that store: opening checkpoints its `-wal`.
    static func policyRow(in store: URL) throws -> [String] {
        var connection: OpaquePointer?
        defer { sqlite3_close(connection) }
        guard sqlite3_open_v2(store.path, &connection, SQLITE_OPEN_READWRITE, nil) == SQLITE_OK else {
            throw SQLiteFailure(message: "open \(store.path)")
        }
        var statement: OpaquePointer?
        defer { sqlite3_finalize(statement) }
        let sql = "SELECT id, revision, \"web_browsing\", \"desktop_control\", \"memory\", \"payment\","
            + " \"send\", \"delete\", \"system_settings\" FROM permission_policy WHERE id = 1"
        guard sqlite3_prepare_v2(connection, sql, -1, &statement, nil) == SQLITE_OK else {
            throw SQLiteFailure(message: String(cString: sqlite3_errmsg(connection)))
        }
        guard sqlite3_step(statement) == SQLITE_ROW else {
            throw SQLiteFailure(message: "no permission_policy row in \(store.path)")
        }
        return (0..<9).map { String(cString: sqlite3_column_text(statement, Int32($0))) }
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
        engineResumePlan(
            marker: try layout.readInstallMarker(), installedBuild: layout.build,
            treePending: layout.isPending, failedBuild: layout.failedBuild
        )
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
