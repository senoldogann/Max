#if os(macOS)
import Foundation
import XCTest
@testable import MaxKit

final class EngineDatabaseBackupTests: XCTestCase {
    func testCopiesExistingSidecarsAndDoesNotRewriteLiveFiles() throws {
        let root = try makeRoot()
        let now = Date()
        let input = ["maxd.sqlite3": "current db", "maxd.sqlite3-wal": "wal", "maxd.sqlite3-shm": "shm"]
        for (name, value) in input { try write(value, name, in: root) }

        let backup = try XCTUnwrap(EngineDatabaseBackup(root: root).save(oldVersion: "1.2.3", now: now))
        XCTAssertEqual(backup.lastPathComponent, "maxd-1.2.3.sqlite3")
        XCTAssertEqual(try String(contentsOf: backup, encoding: .utf8), "current db")
        XCTAssertEqual(try String(contentsOfFile: backup.path + "-wal", encoding: .utf8), "wal")
        XCTAssertEqual(try String(contentsOfFile: backup.path + "-shm", encoding: .utf8), "shm")
        for (name, value) in input {
            XCTAssertEqual(try String(contentsOf: root.appendingPathComponent(name), encoding: .utf8), value)
        }
    }

    func testRetentionIsAtomicAndKeepsLatestThreeVersions() throws {
        let root = try makeRoot()
        try write("db", "maxd.sqlite3", in: root)
        try write("wal", "maxd.sqlite3-wal", in: root)
        let snapshots = EngineDatabaseBackup(root: root)
        for version in 1...4 {
            _ = try snapshots.save(oldVersion: String(version), now: Date(timeIntervalSince1970: Double(version)))
        }
        let directory = root.appendingPathComponent("backups")
        let names = try FileManager.default.contentsOfDirectory(atPath: directory.path)
        XCTAssertEqual(Set(names), Set([2, 3, 4].flatMap { version in
            ["maxd-\(version).sqlite3", "maxd-\(version).sqlite3-wal"]
        }))
    }

    func testSecondCopyOfSameVersionDropsOldSidecarsAndKeepsTheNewBytes() throws {
        let root = try makeRoot()
        let backups = EngineDatabaseBackup(root: root)
        try write("old", "maxd.sqlite3", in: root)
        try write("old wal", "maxd.sqlite3-wal", in: root)
        _ = try backups.save(oldVersion: "1", now: Date())
        try FileManager.default.removeItem(at: root.appendingPathComponent("maxd.sqlite3-wal"))
        try write("new", "maxd.sqlite3", in: root)

        let backup = try XCTUnwrap(backups.save(oldVersion: "1", now: Date()))
        XCTAssertEqual(try String(contentsOf: backup, encoding: .utf8), "new")
        XCTAssertFalse(FileManager.default.fileExists(atPath: backup.path + "-wal"))
    }

    func testEmptyAndUnrelatedBackupFolder() throws {
        let root = try makeRoot()
        let backup = EngineDatabaseBackup(root: root)
        XCTAssertNil(try backup.save(oldVersion: nil, now: Date()))
        try write("db", "maxd.sqlite3", in: root)
        let folder = root.appendingPathComponent("backups")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        try write("keep", "owner-file", in: folder)
        XCTAssertThrowsError(try backup.save(oldVersion: "1.0", now: Date()))
        XCTAssertEqual(try String(contentsOf: folder.appendingPathComponent("owner-file"), encoding: .utf8), "keep")
        XCTAssertEqual(try String(contentsOf: root.appendingPathComponent("maxd.sqlite3"), encoding: .utf8), "db")
    }

    private func makeRoot() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return root
    }

    private func write(_ value: String, _ path: String, in root: URL) throws {
        try value.write(to: root.appendingPathComponent(path), atomically: true, encoding: .utf8)
    }
}
#endif
