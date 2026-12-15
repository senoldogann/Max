#if os(macOS)
import Foundation
import SQLite3
import XCTest
@testable import MaxKit

final class EngineDatabaseSchemaTests: XCTestCase {
    func testReadsUserVersionFromAWALStoreWithoutWritingIt() throws {
        let root = try makeRoot()
        let store = EngineDatabaseSchema.store(in: root)
        let writer = try open(store)
        defer { sqlite3_close(writer) }
        try exec(writer, "PRAGMA journal_mode = WAL; CREATE TABLE t (x); PRAGMA user_version = 15;")
        let before = try Data(contentsOf: store)

        // The writer keeps the store open, as a running maxd would.
        XCTAssertEqual(try EngineDatabaseSchema.read(database: store), 15)
        XCTAssertEqual(try Data(contentsOf: store), before)
    }

    func testReadsUserVersionFromAStoreClosedWithoutItsLog() throws {
        let root = try makeRoot()
        let store = EngineDatabaseSchema.store(in: root)
        let writer = try open(store)
        try exec(writer, "PRAGMA journal_mode = WAL; CREATE TABLE t (x); PRAGMA user_version = 19;")
        sqlite3_close(writer)
        // maxd's SQLite removes the log and shared memory on close; a read-only
        // connection cannot open the store in that state, so the header is read.
        for sidecar in ["-wal", "-shm"] where FileManager.default.fileExists(atPath: store.path + sidecar) {
            try FileManager.default.removeItem(atPath: store.path + sidecar)
        }
        let before = try Data(contentsOf: store)

        XCTAssertEqual(try EngineDatabaseSchema.read(database: store), 19)
        XCTAssertEqual(try Data(contentsOf: store), before)
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.path + "-shm"))
    }

    func testAHeaderThatIsNotSQLiteThrows() {
        XCTAssertThrowsError(try EngineDatabaseSchema.headerVersion(Data(repeating: 7, count: 100))) {
            XCTAssertEqual($0 as? EngineDatabaseSchemaError, .notADatabase)
        }
        XCTAssertThrowsError(try EngineDatabaseSchema.headerVersion(Data("SQLite format 3".utf8)))
    }

    func testAMissingStoreHasNoVersionAndJunkThrows() throws {
        let root = try makeRoot()
        let store = EngineDatabaseSchema.store(in: root)
        XCTAssertNil(try EngineDatabaseSchema.read(database: store))
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.path))

        try Data(repeating: 7, count: 4_096).write(to: store)
        XCTAssertThrowsError(try EngineDatabaseSchema.read(database: store))
    }

    func testRestorePutsTheBackupBackAndKeepsTheReplacedStore() throws {
        let root = try makeRoot()
        let backups = root.appendingPathComponent("backups")
        try FileManager.default.createDirectory(at: backups, withIntermediateDirectories: true)
        let backup = backups.appendingPathComponent("maxd-old.sqlite3")
        try write("old db", to: backup.path)
        try write("migrated db", to: root.appendingPathComponent("maxd.sqlite3").path)
        try write("migrated wal", to: root.appendingPathComponent("maxd.sqlite3-wal").path)

        let now = Date(timeIntervalSince1970: 1_797_000_000)
        XCTAssertEqual(EngineDatabaseRestore.stamp(now), "20261211T144000Z")
        let replaced = root.appendingPathComponent("database-replaced-" + EngineDatabaseRestore.stamp(now))
        try EngineDatabaseRestore(root: root).restore(backup: backup, into: replaced, log: { _ in })

        XCTAssertEqual(try read(root.appendingPathComponent("maxd.sqlite3")), "old db")
        XCTAssertFalse(FileManager.default.fileExists(atPath: root.appendingPathComponent("maxd.sqlite3-wal").path))
        XCTAssertEqual(try read(replaced.appendingPathComponent("maxd.sqlite3")), "migrated db")
        XCTAssertEqual(try read(replaced.appendingPathComponent("maxd.sqlite3-wal")), "migrated wal")
        XCTAssertEqual(try read(backup), "old db")
        let leftovers = try FileManager.default.contentsOfDirectory(atPath: root.path)
            .filter { $0.hasPrefix(".max-db-restore-") }
        XCTAssertEqual(leftovers, [])
    }

    func testRestoreWithoutABackupLeavesTheLiveStore() throws {
        let root = try makeRoot()
        try write("live", to: root.appendingPathComponent("maxd.sqlite3").path)
        let missing = root.appendingPathComponent("backups/maxd-old.sqlite3")
        XCTAssertThrowsError(try EngineDatabaseRestore(root: root).restore(backup: missing, into: root.appendingPathComponent("database-replaced-x"), log: { _ in }))
        XCTAssertEqual(try read(root.appendingPathComponent("maxd.sqlite3")), "live")
    }

    private func makeRoot() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return root
    }

    private func open(_ url: URL) throws -> OpaquePointer {
        var connection: OpaquePointer?
        guard sqlite3_open(url.path, &connection) == SQLITE_OK, let connection else {
            sqlite3_close(connection)
            throw EngineDatabaseSchemaError.sqlite(SQLITE_CANTOPEN)
        }
        return connection
    }

    private func exec(_ connection: OpaquePointer, _ sql: String) throws {
        let status = sqlite3_exec(connection, sql, nil, nil, nil)
        guard status == SQLITE_OK else { throw EngineDatabaseSchemaError.sqlite(status) }
    }

    private func write(_ text: String, to path: String) throws {
        try Data(text.utf8).write(to: URL(fileURLWithPath: path))
    }

    private func read(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }
}
#endif
