import Foundation

/// Whether the bundled engine may replace the installed one, judged by the store schema.
/// maxd refuses a database whose `PRAGMA user_version` is newer than its migrations, so an
/// engine older than the database would exit at every start until someone restored a backup.
public enum EngineSchemaDecision: Equatable, Sendable {
    case allowed
    case refused(engine: Int, database: Int)
}

/// No database yet (a first install) or one at or below the engine's schema is allowed.
public func engineSchemaDecision(bundled: Int, stored: Int?) -> EngineSchemaDecision {
    guard let stored, stored > bundled else { return .allowed }
    return .refused(engine: bundled, database: stored)
}

/// The engine-install.log line for a refused install.
public func engineSchemaRefusalLine(engine: Int, database: Int) -> String {
    "Install refused: engine schema \(engine) is older than database schema \(database)."
}

/// What `maxd --schema-version` printed: one non-negative integer, nothing else.
public func parseEngineSchemaVersion(_ output: String) -> Int? {
    let text = output.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty, text.utf8.count <= 9, text.allSatisfy(\.isASCIIDigit) else { return nil }
    return Int(text)
}

/// A receipt for a bundled build the guard refused, with the schema `maxd --schema-version`
/// reported for it. A later launch of the same app re-checks the database against this schema
/// instead of preparing the engine again, and installs once the database allows it.
public struct EngineSchemaRefusal: Equatable, Sendable {
    public let build: String
    public let schema: Int

    public init(build: String, schema: Int) {
        self.build = build
        self.schema = schema
    }

    public init?(receipt: String) {
        let lines = receipt.split(separator: "\n", omittingEmptySubsequences: false)
        guard lines.count == 2 || (lines.count == 3 && lines[2].isEmpty),
              !lines[0].isEmpty, let schema = parseEngineSchemaVersion(String(lines[1]))
        else { return nil }
        self.init(build: String(lines[0]), schema: schema)
    }

    public var receipt: String { "\(build)\n\(schema)\n" }
}

/// After rolling an engine back, the restored engine can open the live database only if the
/// failed one did not migrate it. When the database moved past the version recorded before
/// activation and a backup of that version exists, the backup goes back in place.
public func engineDatabaseRestoreNeeded(live: Int?, beforeActivation: Int?, hasBackup: Bool) -> Bool {
    guard hasBackup, let live, let beforeActivation else { return false }
    return live > beforeActivation
}

private extension Character {
    var isASCIIDigit: Bool { isASCII && isNumber }
}
