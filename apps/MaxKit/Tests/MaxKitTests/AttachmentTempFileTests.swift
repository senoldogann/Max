import Foundation
import XCTest

@testable import MaxKit

/// Task 574 patch B review: discarding a chip deletes only the
/// copy the picker made, never a file that merely lives in the
/// shared temporary directory.
final class AttachmentTempFileTests: XCTestCase {
    func testOnlyThePickersOwnCopyIsOwned() {
        let temp = FileManager.default.temporaryDirectory
        XCTAssertTrue(isOwnedTempFile(
            temp.appendingPathComponent("max-picked-video-\(UUID().uuidString)-clip.mp4")
        ))
        XCTAssertFalse(isOwnedTempFile(temp.appendingPathComponent("clip.mp4")))
    }

    /// Task 646: the cap state the picker copy, the export watcher
    /// and the download delegate share. At the cap is within it,
    /// one byte past stops, and once passed it stays passed
    /// whatever smaller total is observed after.
    func testByteCapStateStopsPastTheCap() {
        var cap = ByteCapState(limit: 10)
        XCTAssertFalse(cap.add(6))
        XCTAssertFalse(cap.add(4))
        XCTAssertEqual(cap.total, 10)
        XCTAssertTrue(cap.add(1))
        XCTAssertTrue(cap.exceeded)
        XCTAssertTrue(cap.add(1))
        XCTAssertTrue(cap.observe(total: 3))
        XCTAssertEqual(cap.total, 11)

        var observed = ByteCapState(limit: 10)
        XCTAssertFalse(observed.observe(total: 10))
        XCTAssertFalse(observed.observe(total: 4))
        XCTAssertEqual(observed.total, 10)
        XCTAssertTrue(observed.observe(total: 11))
    }

    /// Task 646: the picker copy streams under its cap and stops
    /// there, instead of copying a whole oversized source first.
    func testPickedVideoCopyStopsAtTheCap() throws {
        // The picker copies sit flat in the shared temporary directory,
        // and landq runs up to three Mac checks side by side, so the
        // listing only counts copies carrying this test's own unique
        // name (#842 was rejected when another check's copy appeared).
        let name = "\(UUID().uuidString)-clip.mp4"
        let source = FileManager.default.temporaryDirectory
            .appendingPathComponent("source-" + name)
        try Data(repeating: 7, count: 100).write(to: source)
        defer { try? FileManager.default.removeItem(at: source) }
        func pickedCopies() throws -> Set<String> {
            Set(try FileManager.default.contentsOfDirectory(
                atPath: FileManager.default.temporaryDirectory.path
            ).filter { $0.hasPrefix("max-picked-video-") && $0.hasSuffix("-" + name) })
        }
        let before = try pickedCopies()

        let copy = try XCTUnwrap(
            copyPickedVideoToOwnedTempFile(source, name: name, limitBytes: 100)
        )
        defer { try? FileManager.default.removeItem(at: copy) }
        XCTAssertEqual(try Data(contentsOf: copy).count, 100)

        XCTAssertNil(
            copyPickedVideoToOwnedTempFile(source, name: name, limitBytes: 99)
        )
        // The partial copy is removed, not left in the temp directory.
        XCTAssertEqual(try pickedCopies().subtracting(before), [copy.lastPathComponent])
    }

    func testCappedCopyThrowsPastTheCap() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true
        )
        defer { try? FileManager.default.removeItem(at: directory) }
        let source = directory.appendingPathComponent("source.mp4")
        let destination = directory.appendingPathComponent("copy.mp4")
        try Data(repeating: 7, count: 100).write(to: source)
        XCTAssertThrowsError(
            try copyFileWithCap(from: source, to: destination, limitBytes: 99)
        ) { error in
            XCTAssertEqual(error as? FileCopyCapError, .exceeded(limitBytes: 99))
        }
        // Nothing past the cap was written.
        let written = try destination.resourceValues(forKeys: [.fileSizeKey]).fileSize
        XCTAssertLessThanOrEqual(try XCTUnwrap(written), 99)
    }
}
