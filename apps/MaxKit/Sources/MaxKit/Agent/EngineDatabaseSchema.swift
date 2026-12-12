#if os(macOS)
import Foundation
import SQLite3

/// Reads a store's `PRAGMA user_version` through a read-only SQLite connection, so a
/// running maxd and its WAL are never written. The installer calls it before stopping the
/// engine (the guard) and again with the engine stopped (the marker).
public enum EngineDatabaseSchema {
    public static let storeName = "maxd.sqlite3"

    public static func store(in root: URL) -> URL { root.appendingPathComponent(storeName) }

    /// Nil when there is no database yet.
    ///
    /// A store with a `-wal` file is read through SQLite, because committed changes may
    /// still sit in the log. A store without one was closed cleanly (maxd's SQLite deletes
    /// the log on close), so the main file holds every change and its header is exact. A
    /// read-only connection cannot open that store at all: it would have to create the
    /// `-shm` file, and SQLite refuses with SQLITE_CANTOPEN.
    public static func read(database: URL) throws -> Int? {
        guard FileManager.default.fileExists(atPath: database.path) else { return nil }
        guard FileManager.default.fileExists(atPath: database.path + "-wal") else {
            return try headerVersion(Data(contentsOf: database, options: .mappedIfSafe))
        }
        return try sqliteVersion(database)
    }

    /// `user_version` from a SQLite file header: four big-endian bytes at offset 60.
    static func headerVersion(_ file: Data) throws -> Int {
        let header = Array(file.prefix(100))
        guard header.count == 100, header.prefix(16).elementsEqual(Array("SQLite format 3\u{0}".utf8)) else {
            throw EngineDatabaseSchemaError.notADatabase
        }
        return Int(header[60..<64].reduce(UInt32(0)) { $0 << 8 | UInt32($1) })
    }

    private static func sqliteVersion(_ database: URL) throws -> Int {
        var connection: OpaquePointer?
        let opened = sqlite3_open_v2(database.path, &connection, SQLITE_OPEN_READONLY | SQLITE_OPEN_NOMUTEX, nil)
        defer { sqlite3_close(connection) }
        guard opened == SQLITE_OK, let connection else { throw EngineDatabaseSchemaError.sqlite(opened) }
        sqlite3_busy_timeout(connection, 2_000)
        var statement: OpaquePointer?
        let prepared = sqlite3_prepare_v2(connection, "PRAGMA user_version", -1, &statement, nil)
        defer { sqlite3_finalize(statement) }
        guard prepared == SQLITE_OK else { throw EngineDatabaseSchemaError.sqlite(prepared) }
        let stepped = sqlite3_step(statement)
        guard stepped == SQLITE_ROW else { throw EngineDatabaseSchemaError.sqlite(stepped) }
        return Int(sqlite3_column_int64(statement, 0))
    }
}

public enum EngineDatabaseSchemaError: Error, Equatable {
    case sqlite(Int32)
    /// The file does not start with the SQLite header.
    case notADatabase
}
#endif
