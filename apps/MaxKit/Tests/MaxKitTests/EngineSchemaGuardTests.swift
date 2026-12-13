import XCTest
@testable import MaxKit

final class EngineSchemaGuardTests: XCTestCase {
    func testAnEngineOlderThanTheDatabaseIsRefused() {
        // The incident: a Debug build knowing 14 migrations met a database at 15.
        XCTAssertEqual(engineSchemaDecision(bundled: 14, stored: 15), .refused(engine: 14, database: 15))
        XCTAssertEqual(
            engineSchemaRefusalLine(engine: 14, database: 15),
            "Install refused: engine schema 14 is older than database schema 15."
        )
    }

    func testTheSameOrANewerEngineAndAFirstInstallAreAllowed() {
        XCTAssertEqual(engineSchemaDecision(bundled: 15, stored: 15), .allowed)
        XCTAssertEqual(engineSchemaDecision(bundled: 16, stored: 15), .allowed)
        XCTAssertEqual(engineSchemaDecision(bundled: 0, stored: nil), .allowed)
        XCTAssertEqual(engineSchemaDecision(bundled: 3, stored: 0), .allowed)
    }

    func testOnlyABareIntegerIsASchemaVersion() {
        XCTAssertEqual(parseEngineSchemaVersion("17\n"), 17)
        XCTAssertEqual(parseEngineSchemaVersion("  0 "), 0)
        for reply in ["", "\n", "-1", "17 18", "1.5", "seventeen", "١٧", "9999999999", "17\nwarning"] {
            XCTAssertNil(parseEngineSchemaVersion(reply), reply)
        }
    }

    func testARefusalReceiptRoundTripsAndRejectsJunk() {
        let refusal = EngineSchemaRefusal(build: "abc123", schema: 14)
        XCTAssertEqual(EngineSchemaRefusal(receipt: refusal.receipt), refusal)
        XCTAssertEqual(EngineSchemaRefusal(receipt: "abc123\n14"), refusal)
        for receipt in ["", "abc123", "abc123\n", "\n14\n", "abc123\nx\n", "abc123\n14\nextra"] {
            XCTAssertNil(EngineSchemaRefusal(receipt: receipt), receipt)
        }
    }

    func testTheDatabaseIsRestoredOnlyWhenTheFailedEngineMigratedIt() {
        XCTAssertTrue(engineDatabaseRestoreNeeded(live: 16, beforeActivation: 15, hasBackup: true))
        XCTAssertFalse(engineDatabaseRestoreNeeded(live: 15, beforeActivation: 15, hasBackup: true))
        XCTAssertFalse(engineDatabaseRestoreNeeded(live: 16, beforeActivation: 15, hasBackup: false))
        // Without a marker (an install from an older app) or a database, nothing is restored.
        XCTAssertFalse(engineDatabaseRestoreNeeded(live: 16, beforeActivation: nil, hasBackup: true))
        XCTAssertFalse(engineDatabaseRestoreNeeded(live: nil, beforeActivation: 15, hasBackup: true))
    }
}
