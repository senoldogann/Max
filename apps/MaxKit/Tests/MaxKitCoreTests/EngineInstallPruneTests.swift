import Foundation
import MaxKitCore
import XCTest

/// Task 838: the installer's written rule for stale `engine.broken-*` trees and `uv-cache`.
final class EngineInstallPruneTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    func testStaleBrokenTreeAndStaleCacheArePrunedWithTheirBytes() throws {
        let root = try makeRoot()
        let broken = root.appendingPathComponent("engine.broken-v14")
        try writeFile(
            broken.appendingPathComponent("old.bin"), bytes: 4096,
            modified: now.addingTimeInterval(-2 * 86_400)
        )
        try setModified(broken, now.addingTimeInterval(-25 * 3_600))
        let cache = root.appendingPathComponent("uv-cache")
        try writeFile(
            cache.appendingPathComponent("archive/old.whl"), bytes: 8192,
            modified: now.addingTimeInterval(-31 * 86_400)
        )
        try setModified(cache, now.addingTimeInterval(-31 * 86_400))
        let installed = root.appendingPathComponent("engine")
        try FileManager.default.createDirectory(at: installed, withIntermediateDirectories: false)
        try setModified(installed, now.addingTimeInterval(-90 * 86_400))

        var messages: [String] = []
        let result = pruneEngineInstallArtifacts(root: root, now: now) { messages.append($0) }
        XCTAssertEqual(result.brokenTreesRemoved, 1)
        XCTAssertEqual(result.brokenBytesRemoved, 4096)
        XCTAssertTrue(result.cacheRemoved)
        XCTAssertEqual(result.cacheBytesRemoved, 8192)
        XCTAssertEqual(result.removedBytes, 12_288)
        XCTAssertEqual(result.failures, 0)
        XCTAssertTrue(result.changed)
        XCTAssertFalse(FileManager.default.fileExists(atPath: broken.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: cache.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: installed.path))
        XCTAssertEqual(messages, [])
        XCTAssertEqual(
            engineInstallPruneMessage(result),
            "Prune: broken_trees=1 broken_bytes=4096 cache=removed cache_bytes=8192 failures=0"
        )
    }

    func testRecentSymlinkedAndNonDirectoryPathsAreKept() throws {
        let root = try makeRoot()
        let recentBroken = root.appendingPathComponent("engine.broken-v15")
        try FileManager.default.createDirectory(at: recentBroken, withIntermediateDirectories: false)
        try setModified(recentBroken, now.addingTimeInterval(-3_600))
        let target = root.appendingPathComponent("recovery-target")
        try FileManager.default.createDirectory(at: target, withIntermediateDirectories: false)
        try setModified(target, now.addingTimeInterval(-90 * 86_400))
        let link = root.appendingPathComponent("engine.broken-v16")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: target)
        let brokenFile = root.appendingPathComponent("engine.broken-v17")
        try Data("x".utf8).write(to: brokenFile)
        try setModified(brokenFile, now.addingTimeInterval(-90 * 86_400))
        let recentCache = root.appendingPathComponent("uv-cache")
        try FileManager.default.createDirectory(at: recentCache, withIntermediateDirectories: false)
        try setModified(recentCache, now.addingTimeInterval(-29 * 86_400))

        let result = pruneEngineInstallArtifacts(root: root, now: now) { _ in }
        XCTAssertEqual(result.brokenTreesRemoved, 0)
        XCTAssertFalse(result.cacheRemoved)
        XCTAssertFalse(result.changed)
        XCTAssertTrue(FileManager.default.fileExists(atPath: recentBroken.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: target.path))
        XCTAssertEqual(
            try FileManager.default.destinationOfSymbolicLink(atPath: link.path), target.path
        )
        XCTAssertTrue(FileManager.default.fileExists(atPath: brokenFile.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: recentCache.path))
        XCTAssertFalse(try FileManager.default.contentsOfDirectory(atPath: root.path).contains { $0.hasPrefix("uv-cache.prune-") })
    }

    func testCacheUseRefreshesItsAgeBeforeTheRulePrunesIt() throws {
        let root = try makeRoot()
        let cache = root.appendingPathComponent("uv-cache")
        try writeFile(
            cache.appendingPathComponent("old.whl"), bytes: 5000,
            modified: now.addingTimeInterval(-40 * 86_400)
        )
        try setModified(cache, now.addingTimeInterval(-40 * 86_400))
        XCTAssertTrue(markEngineInstallCacheUsed(root: root, now: now))

        let attributes = try FileManager.default.attributesOfItem(atPath: cache.path)
        let modified = try XCTUnwrap(attributes[.modificationDate] as? Date)
        XCTAssertEqual(modified.timeIntervalSince1970, now.timeIntervalSince1970, accuracy: 1)
        var result = pruneEngineInstallArtifacts(root: root, now: now.addingTimeInterval(29 * 86_400)) {
            _ in
        }
        XCTAssertFalse(result.cacheRemoved)
        result = pruneEngineInstallArtifacts(root: root, now: now.addingTimeInterval(31 * 86_400)) {
            _ in
        }
        XCTAssertTrue(result.cacheRemoved)
        XCTAssertEqual(result.cacheBytesRemoved, 5000)
    }

    func testSymlinkedCacheIsLeftUntouched() throws {
        let root = try makeRoot()
        let target = root.appendingPathComponent("recovery-cache")
        try FileManager.default.createDirectory(at: target, withIntermediateDirectories: false)
        try setModified(target, now.addingTimeInterval(-90 * 86_400))
        let cache = root.appendingPathComponent("uv-cache")
        try FileManager.default.createSymbolicLink(at: cache, withDestinationURL: target)

        let result = pruneEngineInstallArtifacts(root: root, now: now) { _ in }
        XCTAssertFalse(result.cacheRemoved)
        XCTAssertTrue(FileManager.default.fileExists(atPath: target.path))
        XCTAssertEqual(
            try FileManager.default.destinationOfSymbolicLink(atPath: cache.path), target.path
        )
    }

    func testLargeCacheMovesToTombstoneAtBudgetAndContinues() throws {
        let root = try makeRoot()
        let cache = root.appendingPathComponent("uv-cache")
        let old = now.addingTimeInterval(-31 * 86_400)
        for index in 0..<40 {
            try writeFile(cache.appendingPathComponent("f\(index).bin"), bytes: 10, modified: old)
        }
        try setModified(cache, old)
        let first = pruneEngineInstallArtifacts(
            root: root, now: now, budget: .init(maxEntries: 6, maxDuration: 60), log: { _ in }
        )
        XCTAssertTrue(first.incomplete)
        XCTAssertFalse(FileManager.default.fileExists(atPath: cache.path))
        XCTAssertEqual(
            try FileManager.default.contentsOfDirectory(atPath: root.path)
                .filter { $0.hasPrefix("uv-cache.prune-") }.count, 1
        )
        var removed = first.cacheBytesRemoved
        for _ in 0..<20 where removed < 400 {
            removed += pruneEngineInstallArtifacts(
                root: root, now: now, budget: .init(maxEntries: 6, maxDuration: 60), log: { _ in }
            ).cacheBytesRemoved
        }
        XCTAssertEqual(removed, 400)
        XCTAssertTrue(try FileManager.default.contentsOfDirectory(atPath: root.path).isEmpty)
    }

    func testSymlinkSwappedMidTraversalIsNotFollowed() throws {
        let root = try makeRoot()
        let cache = root.appendingPathComponent("uv-cache")
        let old = now.addingTimeInterval(-31 * 86_400)
        let swap = cache.appendingPathComponent("swap")
        try writeFile(swap.appendingPathComponent("inside.bin"), bytes: 100, modified: old)
        try setModified(cache, old)
        let outside = root.appendingPathComponent("outside")
        try writeFile(outside.appendingPathComponent("keep.bin"), bytes: 777, modified: old)
        let result = pruneEngineInstallArtifacts(root: root, now: now, beforeEntry: { url in
            if url.lastPathComponent == "swap" {
                try? FileManager.default.removeItem(at: url)
                try? FileManager.default.createSymbolicLink(at: url, withDestinationURL: outside)
            }
        }, log: { _ in })
        XCTAssertFalse(result.cacheRemoved)
        XCTAssertTrue(result.incomplete)
        XCTAssertTrue(FileManager.default.fileExists(atPath: outside.appendingPathComponent("keep.bin").path))
    }

    func testZeroBudgetStopsBeforeListingRootOrTouchingWideCache() throws {
        let root = try makeRoot()
        let cache = root.appendingPathComponent("uv-cache")
        let old = now.addingTimeInterval(-31 * 86_400)
        for index in 0..<40 {
            try writeFile(cache.appendingPathComponent("f\(index).bin"), bytes: 10, modified: old)
        }
        try setModified(cache, old)

        let result = pruneEngineInstallArtifacts(
            root: root, now: now, budget: .init(maxEntries: 0, maxDuration: 60), log: { _ in }
        )
        XCTAssertTrue(result.incomplete)
        XCTAssertFalse(result.changed)
        XCTAssertEqual(result.failures, 0)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: root.path), ["uv-cache"])
        XCTAssertTrue(FileManager.default.fileExists(atPath: cache.appendingPathComponent("f39.bin").path))
    }

    func testZeroDurationStopsBeforeListingRootOrTouchingStaleCache() throws {
        let root = try makeRoot()
        let cache = root.appendingPathComponent("uv-cache")
        let old = now.addingTimeInterval(-31 * 86_400)
        try writeFile(cache.appendingPathComponent("old.whl"), bytes: 64, modified: old)
        try setModified(cache, old)

        let result = pruneEngineInstallArtifacts(
            root: root, now: now, budget: .init(maxEntries: 100, maxDuration: 0), log: { _ in }
        )
        XCTAssertTrue(result.incomplete)
        XCTAssertFalse(result.changed)
        XCTAssertEqual(result.failures, 0)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: root.path), ["uv-cache"])
        XCTAssertTrue(FileManager.default.fileExists(atPath: cache.appendingPathComponent("old.whl").path))
    }

    func testNestedSymlinkInTombstoneIsRemovedAsLinkWithoutTraversal() throws {
        let root = try makeRoot()
        let old = now.addingTimeInterval(-31 * 86_400)
        let cache = root.appendingPathComponent("uv-cache")
        try writeFile(cache.appendingPathComponent("archive/data.bin"), bytes: 120, modified: old)
        let outside = root.appendingPathComponent("outside-target")
        try writeFile(outside.appendingPathComponent("keep.bin"), bytes: 700, modified: old)
        try FileManager.default.createSymbolicLink(
            at: cache.appendingPathComponent("archive/outside-link"), withDestinationURL: outside
        )
        try setModified(cache, old)

        let result = pruneEngineInstallArtifacts(root: root, now: now, log: { _ in })
        XCTAssertTrue(result.cacheRemoved)
        XCTAssertEqual(result.cacheBytesRemoved, 120)
        XCTAssertEqual(result.failures, 0)
        XCTAssertFalse(result.incomplete)
        XCTAssertFalse(FileManager.default.fileExists(atPath: cache.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: outside.appendingPathComponent("keep.bin").path))
        XCTAssertEqual(
            try FileManager.default.contentsOfDirectory(atPath: root.path).filter { $0.contains(".prune-") }, []
        )
    }

    func testStuckTombstoneDoesNotBlockAnotherTombstone() throws {
        let root = try makeRoot()
        let old = now.addingTimeInterval(-31 * 86_400)
        let stuck = root.appendingPathComponent("engine.broken-a.prune-1")
        try writeFile(stuck.appendingPathComponent("swap/inside.bin"), bytes: 30, modified: old)
        let outside = root.appendingPathComponent("outside-target")
        try writeFile(outside.appendingPathComponent("keep.bin"), bytes: 700, modified: old)
        let good = root.appendingPathComponent("engine.broken-z.prune-2")
        try writeFile(good.appendingPathComponent("gone.bin"), bytes: 77, modified: old)

        let result = pruneEngineInstallArtifacts(root: root, now: now, beforeEntry: { url in
            if url.lastPathComponent == "swap" {
                try? FileManager.default.removeItem(at: url)
                try? FileManager.default.createSymbolicLink(at: url, withDestinationURL: outside)
            }
        }, log: { _ in })
        XCTAssertEqual(result.brokenTreesRemoved, 1)
        XCTAssertEqual(result.brokenBytesRemoved, 77)
        XCTAssertGreaterThanOrEqual(result.failures, 1)
        XCTAssertTrue(result.incomplete)
        XCTAssertFalse(FileManager.default.fileExists(atPath: good.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: stuck.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: outside.appendingPathComponent("keep.bin").path))
    }

    func testWideTombstoneProgressesIncrementallyAndResumes() throws {
        let root = try makeRoot()
        let old = now.addingTimeInterval(-31 * 86_400)
        let tombstone = root.appendingPathComponent("uv-cache.prune-1")
        for index in 0..<120 {
            try writeFile(tombstone.appendingPathComponent("entry-\(index).bin"), bytes: 4, modified: old)
        }
        let budget = EngineInstallPruneBudget(maxEntries: 16, maxDuration: 60)
        let first = pruneEngineInstallArtifacts(root: root, now: now, budget: budget, log: { _ in })
        XCTAssertTrue(first.incomplete)
        XCTAssertFalse(first.cacheRemoved)
        XCTAssertGreaterThan(first.cacheBytesRemoved, 0)
        XCTAssertLessThan(first.cacheBytesRemoved, 480)
        var total = first.cacheBytesRemoved
        for _ in 0..<30 where total < 480 {
            total += pruneEngineInstallArtifacts(root: root, now: now, budget: budget, log: { _ in }).cacheBytesRemoved
        }
        XCTAssertEqual(total, 480)
        XCTAssertTrue(try FileManager.default.contentsOfDirectory(atPath: root.path).isEmpty)
    }

    private func makeRoot() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        return root
    }

    private func writeFile(_ url: URL, bytes: Int, modified: Date) throws {
        try FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        try Data(repeating: 0x41, count: bytes).write(to: url)
        try setModified(url, modified)
    }

    private func setModified(_ url: URL, _ date: Date) throws {
        try FileManager.default.setAttributes([.modificationDate: date], ofItemAtPath: url.path)
    }
}
