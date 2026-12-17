import Foundation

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

/// What one prune pass removed, in counts and bytes measured at the installer paths.
public struct EngineInstallPruneResult: Equatable, Sendable {
    public var brokenTreesRemoved = 0
    public var brokenBytesRemoved: Int64 = 0
    public var cacheRemoved = false
    public var cacheBytesRemoved: Int64 = 0
    public var failures = 0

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
}

/// Prunes only stale direct children of `root` that match the rule; symlinks, files,
/// recent directories and every other path stay untouched. Errors never stop the pass.
public func pruneEngineInstallArtifacts(
    root: URL, now: Date, log: (String) -> Void = { _ in }
) -> EngineInstallPruneResult {
    var result = EngineInstallPruneResult()
    let keys: Set<URLResourceKey> = [
        .isDirectoryKey, .isSymbolicLinkKey, .contentModificationDateKey
    ]
    let entries: [URL]
    do {
        entries = try FileManager.default.contentsOfDirectory(
            at: root, includingPropertiesForKeys: Array(keys), options: []
        )
    } catch {
        result.failures += 1
        log("Could not list the engine root to prune old files: \(error.localizedDescription)")
        return result
    }
    let brokenCutoff = now.addingTimeInterval(-EngineInstallPrunePolicy.brokenTreeRetention)
    let cacheCutoff = now.addingTimeInterval(-EngineInstallPrunePolicy.cacheRetention)
    for entry in entries {
        let name = entry.lastPathComponent
        let isBroken = name.hasPrefix(EngineInstallPrunePolicy.brokenTreePrefix)
            && name.count > EngineInstallPrunePolicy.brokenTreePrefix.count
        let isCache = name == EngineInstallPrunePolicy.cacheDirectoryName
        guard isBroken || isCache else { continue }
        do {
            let values = try entry.resourceValues(forKeys: keys)
            guard values.isDirectory == true, values.isSymbolicLink != true,
                  let modified = values.contentModificationDate else { continue }
            if isBroken && modified < brokenCutoff {
                let bytes = regularFileBytes(in: entry)
                try FileManager.default.removeItem(at: entry)
                result.brokenTreesRemoved += 1
                result.brokenBytesRemoved += bytes
            } else if isCache && modified < cacheCutoff {
                let bytes = regularFileBytes(in: entry)
                try FileManager.default.removeItem(at: entry)
                result.cacheRemoved = true
                result.cacheBytesRemoved += bytes
            }
        } catch {
            result.failures += 1
            log("Could not prune \(name): \(error.localizedDescription)")
        }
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

private func regularFileBytes(in directory: URL) -> Int64 {
    let keys: Set<URLResourceKey> = [.isDirectoryKey, .isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey]
    guard let entries = try? FileManager.default.contentsOfDirectory(
        at: directory, includingPropertiesForKeys: Array(keys), options: []
    ) else { return 0 }
    var total: Int64 = 0
    for entry in entries {
        guard let values = try? entry.resourceValues(forKeys: keys),
              values.isSymbolicLink != true else { continue }
        if values.isDirectory == true {
            total += regularFileBytes(in: entry)
        } else if values.isRegularFile == true, let size = values.fileSize {
            total += Int64(size)
        }
    }
    return total
}
