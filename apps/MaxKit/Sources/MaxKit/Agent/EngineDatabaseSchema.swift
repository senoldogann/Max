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
    public static func read(database: URL) throws -> Int? {
        guard FileManager.default.fileExists(atPath: database.path) else { return nil }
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
}
#endif
