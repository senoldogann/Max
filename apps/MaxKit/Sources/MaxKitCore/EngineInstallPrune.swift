import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

/// Task 838: the installer's written prune rule for its own Application Support folder.
///
/// A legacy `engine.broken-*` directory is removed once its own modification date is
/// older than 24 hours. The private `uv-cache` directory is removed once it has not
/// been used for 30 days; each successful dependency sync refreshes its date.
public enum EngineInstallPrunePolicy {
    public static let brokenTreePrefix = "engine.broken-"
    public static let brokenTreeRetention: TimeInterval = 24 * 60 * 60
    public static let cacheDirectoryName = "uv-cache"
    public static let cacheRetention: TimeInterval = 30 * 24 * 60 * 60
}

public struct EngineInstallPruneBudget: Equatable, Sendable {
    public var maxEntries: Int; public var maxDuration: TimeInterval
    public init(maxEntries: Int = 512, maxDuration: TimeInterval = 0.05) { self.maxEntries = maxEntries; self.maxDuration = maxDuration }
}

/// What one prune pass removed, in counts and bytes measured at the installer paths.
public struct EngineInstallPruneResult: Equatable, Sendable {
    public var brokenTreesRemoved = 0
    public var brokenBytesRemoved: Int64 = 0
    public var cacheRemoved = false
    public var cacheBytesRemoved: Int64 = 0
    public var failures = 0
    public var incomplete = false

    public var changed: Bool { brokenTreesRemoved > 0 || cacheRemoved }
    public var removedBytes: Int64 { brokenBytesRemoved + cacheBytesRemoved }
}

/// One line for `engine-install.log` when a prune pass changed the folder.
public func engineInstallPruneMessage(_ result: EngineInstallPruneResult) -> String {
    let cache = result.cacheRemoved ? "removed" : "kept"
    return "Prune: broken_trees=\(result.brokenTreesRemoved)"
        + " broken_bytes=\(result.brokenBytesRemoved)"
        + " cache=\(cache) cache_bytes=\(result.cacheBytesRemoved)"
        + " failures=\(result.failures)"
        + (result.incomplete ? " incomplete=1" : "")
}

/// Prunes only stale direct children of `root` that match the rule; symlinks, files,
/// recent directories and every other path stay untouched. Errors never stop the pass.
/// Stale trees become `.prune-*` tombstones before budgeted deletion; root and entries are re-lstat'ed.
public func pruneEngineInstallArtifacts(
    root: URL, expectedRoot: URL? = nil, now: Date,
    budget: EngineInstallPruneBudget = EngineInstallPruneBudget(),
    beforeEntry: ((URL) -> Void)? = nil, log: (String) -> Void
) -> EngineInstallPruneResult {
    var result = EngineInstallPruneResult()
    let rootPath = root.standardizedFileURL.path; let rootFD = open(rootPath, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    var rootInfo = stat()
    guard rootPath == (expectedRoot ?? root).standardizedFileURL.path, rootFD >= 0,
          fstat(rootFD, &rootInfo) == 0, mode(rootInfo) == S_IFDIR, rootInfo.st_uid == getuid() else {
        if rootFD >= 0 { close(rootFD) }
        result.failures += 1; log("Refused to prune: unvalidated installer root."); return result
    }
    defer { close(rootFD) }
    let keys: Set<URLResourceKey> = [.contentModificationDateKey]
    guard sameEntry(rootPath, rootInfo),
          let entries = try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: Array(keys), options: []) else {
        result.failures += 1; log("Could not list the engine root to prune old files."); return result
    }
    var visited = 0, stopped = false; let started = Date()
    func takeBudget() -> Bool {
        if visited >= budget.maxEntries || Date().timeIntervalSince(started) >= budget.maxDuration {
            stopped = true; return false
        }
        visited += 1; return true
    }
    func removeEntry(_ url: URL, parent: URL, parentInfo: stat) -> (bytes: Int64, done: Bool) {
        if !takeBudget() { return (0, false) }
        beforeEntry?(url); let path = url.path
        guard sameEntry(rootPath, rootInfo), sameEntry(parent.path, parentInfo), let info = lstatInfo(path), mode(info) != S_IFLNK else { stopped = true; return (0, false) }
        if mode(info) == S_IFREG {
            guard sameEntry(rootPath, rootInfo), sameEntry(parent.path, parentInfo), let fresh = lstatInfo(path), mode(fresh) == S_IFREG else { stopped = true; return (0, false) }
            return unlink(path) == 0 ? (Int64(fresh.st_size), true) : (0, false)
        }
        guard mode(info) == S_IFDIR, let names = try? FileManager.default.contentsOfDirectory(atPath: path) else { return (0, false) }
        var bytes: Int64 = 0
        for name in names {
            let child = removeEntry(url.appendingPathComponent(name), parent: url, parentInfo: info)
            bytes += child.bytes; if !child.done { return (bytes, false) }
        }
        guard sameEntry(rootPath, rootInfo), sameEntry(parent.path, parentInfo), sameEntry(path, info) else { stopped = true; return (bytes, false) }
        return rmdir(path) == 0 ? (bytes, true) : (bytes, false)
    }
    let brokenPrefix = EngineInstallPrunePolicy.brokenTreePrefix
    let cacheName = EngineInstallPrunePolicy.cacheDirectoryName
    func finish(_ url: URL, broken: Bool) -> Bool {
        let outcome = removeEntry(url, parent: root, parentInfo: rootInfo)
        if broken { result.brokenBytesRemoved += outcome.bytes } else { result.cacheBytesRemoved += outcome.bytes }
        if outcome.done { if broken { result.brokenTreesRemoved += 1 } else { result.cacheRemoved = true }; return true }
        result.incomplete = true; if !stopped { result.failures += 1; log("Could not finish pruning \(url.lastPathComponent).") }
        return false
    }
    func isTombstone(_ name: String) -> Bool {
        name.hasPrefix(cacheName + ".prune-") || (name.hasPrefix(brokenPrefix) && name.contains(".prune-"))
    }
    for entry in entries where isTombstone(entry.lastPathComponent) {
        if !finish(entry, broken: entry.lastPathComponent.hasPrefix(brokenPrefix)) { return result }
    }
    let brokenCutoff = now.addingTimeInterval(-EngineInstallPrunePolicy.brokenTreeRetention)
    let cacheCutoff = now.addingTimeInterval(-EngineInstallPrunePolicy.cacheRetention)
    for entry in entries {
        let name = entry.lastPathComponent, isBroken = name.hasPrefix(brokenPrefix) && name.count > brokenPrefix.count
        guard !isTombstone(name), isBroken || name == cacheName,
              let info = lstatInfo(entry.path), mode(info) == S_IFDIR, mode(info) != S_IFLNK,
              let modified = try? entry.resourceValues(forKeys: keys).contentModificationDate,
              modified < (isBroken ? brokenCutoff : cacheCutoff) else { continue }
        let tombstone = root.appendingPathComponent("\(name).prune-\(Int(now.timeIntervalSince1970))")
        guard sameEntry(rootPath, rootInfo), sameEntry(entry.path, info),
              lstatInfo(tombstone.path) == nil, rename(entry.path, tombstone.path) == 0 else {
            result.failures += 1; log("Could not rename stale \(name) for pruning."); continue
        }
        if !finish(tombstone, broken: isBroken) { return result }
    }
    return result
}

/// Refreshes the cache directory date after a successful dependency sync, so a cache
/// in regular use stays younger than the 30-day stale rule.
@discardableResult
public func markEngineInstallCacheUsed(root: URL, now: Date) -> Bool {
    let cache = root.appendingPathComponent(EngineInstallPrunePolicy.cacheDirectoryName)
    let keys: Set<URLResourceKey> = [.isDirectoryKey, .isSymbolicLinkKey]
    guard let values = try? cache.resourceValues(forKeys: keys),
          values.isDirectory == true, values.isSymbolicLink != true else { return false }
    do {
        try FileManager.default.setAttributes([.modificationDate: now], ofItemAtPath: cache.path)
        return true
    } catch {
        return false
    }
}

private func lstatInfo(_ path: String) -> stat? {
    var info = stat()
    return lstat(path, &info) == 0 ? info : nil
}

private func mode(_ info: stat) -> mode_t { info.st_mode & S_IFMT }

private func sameEntry(_ path: String, _ info: stat) -> Bool {
    guard let current = lstatInfo(path) else { return false }
    return mode(current) == mode(info) && current.st_dev == info.st_dev && current.st_ino == info.st_ino
}
