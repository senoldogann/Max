import Foundation
import ImageIO

/// The video half of `AttachmentLoader` (task 574 patch B review),
/// split for the file-size rule: a session file cache so a clip
/// downloads once, cancellable coalesced downloads, and posters
/// drawn only from a clip already on disk.

/// One downloaded clip the session keeps: its file in the loader's
/// cache directory and the size eviction counts.
struct CachedVideoFile: Equatable, Sendable {
    var url: URL
    var byteSize: Int
}

/// One in-flight video download and the callers waiting on it.
/// Main-actor isolated like the loader that owns it; a waiter
/// resumes `true` once the clip is in the cache (with a use
/// reserved for it) and `false` on failure or its own cancellation.
@MainActor
final class VideoDownload {
    let staging: URL
    /// The revoke generation at download start; a revoke landing
    /// during it drops the clip instead of caching it (893).
    let generation: Int
    var task: Task<Void, Never>?
    var waiters: [UUID: CheckedContinuation<Bool, Never>] = [:]

    init(staging: URL, generation: Int) {
        self.staging = staging
        self.generation = generation
    }
}

/// A playing view's hold on a cached clip's temporary file
/// (task 646): while a lease lives, eviction cannot take the file
/// under the player, and releasing the last lease deletes the
/// file, as the spec says a video's temporary file goes with its
/// view. The view releases it in its tear-down; dropping it
/// without releasing does the same. Main-actor isolated like the
/// loader that issued it.
@MainActor
final class VideoFileLease {
    let url: URL
    private let id: String
    private weak var loader: AttachmentLoader?
    private var released = false

    init(url: URL, id: String, loader: AttachmentLoader) {
        self.url = url
        self.id = id
        self.loader = loader
    }

    func release() {
        guard !released else { return }
        released = true
        loader?.releaseVideoLease(id)
    }

    // Isolated, as in `AttachmentLoader`: the hold is main-actor
    // state a nonisolated deinit may not touch.
    isolated deinit {
        if !released {
            loader?.releaseVideoLease(id)
        }
    }
}

/// The cache entry to evict next — the oldest not in use — or nil
/// when the cache is within both bounds or everything in it is in
/// use (it then shrinks as uses end, never under a reader).
func videoCacheVictim(
    order: [String], uses: [String: Int], fileCount: Int, byteCount: Int,
    maxFiles: Int, maxBytes: Int
) -> String? {
    guard fileCount > maxFiles || byteCount > maxBytes else { return nil }
    return order.first { (uses[$0] ?? 0) == 0 }
}

extension AttachmentLoader {

    /// One video attachment's temporary file, leased to the
    /// calling view, or nil while it loads, when it cannot be
    /// had, or when the engine does not list `attachments`. The
    /// lease is a use reservation: later downloads cannot evict
    /// the file under a playing clip, and releasing the last
    /// lease deletes it, as the spec says (task 646) — a share or
    /// save makes its own copy first. While a lease lives, asks
    /// for the same clip share the cached file (at most two
    /// files, about 500 MiB, oldest not in use evicted).
    /// Concurrent asks share one download. Cancelling the calling
    /// task stops its wait at once, and cancels the download
    /// itself when no waiter remains. `forceRefresh` bypasses
    /// the failure memory, for a tap or Try again after a failed
    /// load; a cached clip is served either way.
    func videoFile(
        id: String, name: String, forceRefresh: Bool = false, freshDownload: Bool = false
    ) async -> VideoFileLease? {
        pruneExpiredFailures()
        guard !Task.isCancelled else { return nil }
        if forceRefresh { videoFailedAt[id] = nil }
        if let cached = cachedVideoEntry(id) {
            // Revoked kept clip: never leased again (893).
            guard !revokedIDs.contains(id) else { return nil }
            videoCacheUses[id, default: 0] += 1
            videoCacheDeleteWhenUnused.remove(id)
            touchVideoCache(id)
            return VideoFileLease(url: cached.url, id: id, loader: self)
        }
        if !forceRefresh, recentlyFailed(videoFailedAt[id]) { return nil }
        let generation = revokeGenerations[id] ?? 0
        guard isAvailable, let download = startVideoDownload(id: id, name: name, fresh: freshDownload)
        else { return nil }
        let waiterID = UUID()
        let cached: Bool = await withTaskCancellationHandler {
            await withCheckedContinuation { continuation in
                download.waiters[waiterID] = continuation
            }
        } onCancel: {
            // `self` is main-actor isolated and so Sendable: hand it to
            // the main-actor task as is. A `[weak self]` capture here
            // made Swift 6 reject sending it out of the nonisolated
            // handler; the strong reference lives only until this task
            // has run.
            Task { @MainActor in
                self.cancelVideoWaiter(id: id, download: download, waiterID: waiterID)
            }
        }
        guard cached else { return nil }
        // The finished download reserved one cache use for this
        // waiter, so pruning could not evict the clip before it
        // was handed out; that reservation becomes the lease's
        // hold for as long as the view plays it (task 646).
        let entry = cachedVideoEntry(id)
        guard !Task.isCancelled, (revokeGenerations[id] ?? 0) == generation, let entry else {
            releaseVideoLease(id)
            return nil
        }
        videoCacheDeleteWhenUnused.remove(id)
        touchVideoCache(id)
        return VideoFileLease(url: entry.url, id: id, loader: self)
    }

    /// Drops all cached for `id`: gone/unpaired (task 893).
    /// A clip in use goes when its last lease ends.
    func revoke(id: String) {
        revokedIDs.insert(id)
        revokeGenerations[id, default: 0] += 1
        evictBytes(id: id)
        evictThumbnails(id: id)
        guard videoCache[id] != nil else { return }
        if (videoCacheUses[id] ?? 0) == 0 {
            removeCachedVideo(id)
        } else {
            videoCacheDeleteWhenUnused.insert(id)
        }
    }

    /// Whether a kept clip for `id` is in use (task 893).
    func isVideoInUse(id: String) -> Bool {
        videoCache[id] != nil && (videoCacheUses[id] ?? 0) > 0
    }

    /// Video downloaded now, never kept clip (task 893), as
    /// `freshBytes`. Kept clip/earlier download dropped first;
    /// nil when gone, unpaired, offline, in use, revoked.
    func freshVideoFile(id: String, name: String) async -> VideoFileLease? {
        guard isAvailable else { revoke(id: id); return nil }
        revoke(id: id)
        guard videoCache[id] == nil else { return nil }
        if let download = videoDownloads[id] {
            videoDownloads[id] = nil
            download.task?.cancel()
            for waiter in download.waiters.values { waiter.resume(returning: false) }
            download.waiters = [:]
        }
        revokedIDs.remove(id)
        let generation = revokeGenerations[id] ?? 0
        let lease = await videoFile(id: id, name: name, forceRefresh: true, freshDownload: true)
        guard let lease, (revokeGenerations[id] ?? 0) == generation else {
            lease?.release()
            revoke(id: id)
            return nil
        }
        return lease
    }

    /// A playing view went: its hold ends, and the temporary file
    /// is deleted once no use remains — a poster still drawing
    /// from it finishes first, and a newer lease cancels the
    /// deletion by taking the file over.
    func releaseVideoLease(_ id: String) {
        videoCacheDeleteWhenUnused.insert(id)
        releaseVideoCacheUse(id)
    }

    /// One video attachment's poster frame, drawn only from a clip
    /// already downloaded into the session cache: nil when the clip
    /// is not on disk, and never a download to find out — a bubble
    /// scrolling by must not fetch a whole clip for its poster.
    /// The drawn poster caches like a thumbnail.
    func cachedVideoPoster(id: String) async -> CGImage? {
        pruneExpiredFailures()
        let key = "\(id)@poster"
        if let poster = thumbnails[key] {
            touchThumbnail(key)
            return poster
        }
        let generation = revokeGenerations[id] ?? 0
        if let shared = posterTasks[key] {
            let poster = await shared.task.value
            return (revokeGenerations[id] ?? 0) == shared.generation ? poster : nil
        }
        guard !revokedIDs.contains(id) else { return nil }
        if recentlyFailed(thumbnailFailedAt[key]) { return nil }
        guard let cached = cachedVideoEntry(id) else { return nil }
        // Hold the file against eviction while the frame draws.
        videoCacheUses[id, default: 0] += 1
        touchVideoCache(id)
        let task = Task<CGImage?, Never> {
            await videoPosterImage(url: cached.url, maxPixelSize: 512)
        }
        posterTasks[key] = (task, generation)
        let poster = await task.value
        posterTasks[key] = nil
        releaseVideoCacheUse(id)
        guard (revokeGenerations[id] ?? 0) == generation else {
            return nil
        }
        if let poster {
            storeThumbnail(poster, key: key)
            thumbnailFailedAt[key] = nil
        } else {
            thumbnailFailedAt[key] = .now
        }
        return Task.isCancelled ? nil : poster
    }

    /// The poster for a video bubble, kept under its old name for
    /// the views: as `cachedVideoPoster(id:)`, so it returns nil
    /// rather than downloading a full clip just for a poster. The
    /// clip itself loads through `videoFile(id:name:forceRefresh:)`
    /// on the owner's tap, after which the poster can draw.
    func videoPoster(id: String, name: String) async -> CGImage? {
        await cachedVideoPoster(id: id)
    }

    /// The download for `id`, joining the one in flight or starting
    /// it into the cache directory under the published size cap
    /// when the engine has named one. Nil when the cache directory
    /// cannot be made; that failure is remembered like any other.
    private func startVideoDownload(id: String, name: String, fresh: Bool = false) -> VideoDownload? {
        if let existing = videoDownloads[id] { return existing }
        do {
            try FileManager.default.createDirectory(
                at: videoCacheDirectory, withIntermediateDirectories: true
            )
        } catch {
            videoFailedAt[id] = .now
            return nil
        }
        let staging = videoCacheDirectory.appendingPathComponent(
            "\(UUID().uuidString).\(videoFileExtension(name: name))"
        )
        let download = VideoDownload(staging: staging, generation: revokeGenerations[id] ?? 0)
        videoDownloads[id] = download
        let client = self.client
        let maxBytes = publishedVideoMaxBytes
        // Strong `self`: the loader lives until the download
        // settles, so its waiters always resume; finishing (or the
        // last waiter's cancellation) breaks the cycle.
        download.task = Task {
            var succeeded = false
            do {
                try await client.downloadAttachment(
                    id: id, to: staging, maxBytes: maxBytes, fresh: fresh
                )
                succeeded = true
            } catch {
                succeeded = false
            }
            self.finishVideoDownload(id: id, download: download, succeeded: succeeded)
        }
        return download
    }

    /// The published `video_max_bytes` as a download cap, when the
    /// engine named a positive one; nil leaves the client's own
    /// ceiling. A zero is an engine with no video to send, not a
    /// cap on reading a clip already stored.
    private var publishedVideoMaxBytes: Int? {
        guard let published = engine?.attachmentLimits?.videoMaxBytes,
            published > 0
        else { return nil }
        return published
    }

    /// A download settled: into the cache with a use reserved for
    /// each waiter, or remembered as failed. A download nobody
    /// waits on any more (the last waiter cancelled it) only
    /// cleans its staging file up and records nothing.
    private func finishVideoDownload(
        id: String, download: VideoDownload, succeeded: Bool
    ) {
        guard videoDownloads[id] === download else {
            try? FileManager.default.removeItem(at: download.staging)
            return
        }
        videoDownloads[id] = nil
        let waiters = Array(download.waiters.values)
        download.waiters = [:]
        guard (revokeGenerations[id] ?? 0) == download.generation else {
            try? FileManager.default.removeItem(at: download.staging)
            for waiter in waiters { waiter.resume(returning: false) }
            return
        }
        let size = (try? download.staging.resourceValues(forKeys: [.fileSizeKey]))?
            .fileSize
        guard succeeded, let size, size > 0 else {
            try? FileManager.default.removeItem(at: download.staging)
            videoFailedAt[id] = .now
            for waiter in waiters { waiter.resume(returning: false) }
            return
        }
        registerCachedVideo(id: id, url: download.staging, byteSize: size)
        revokedIDs.remove(id)
        videoFailedAt[id] = nil
        thumbnailFailedAt["\(id)@poster"] = nil
        videoCacheUses[id, default: 0] += waiters.count
        pruneVideoCache()
        for waiter in waiters { waiter.resume(returning: true) }
    }

    /// One waiter stopped waiting: it resumes at once, and when it
    /// was the last, the download is cancelled with it. A waiter
    /// the finish already resumed is not here to cancel.
    private func cancelVideoWaiter(
        id: String, download: VideoDownload, waiterID: UUID
    ) {
        guard videoDownloads[id] === download,
            let waiter = download.waiters.removeValue(forKey: waiterID)
        else { return }
        waiter.resume(returning: false)
        if download.waiters.isEmpty {
            videoDownloads[id] = nil
            download.task?.cancel()
        }
    }

    /// The cached clip for `id`, dropping the entry when its file
    /// is gone (the system purged the cache directory) so the next
    /// ask downloads it again instead of copying nothing.
    private func cachedVideoEntry(_ id: String) -> CachedVideoFile? {
        guard let cached = videoCache[id] else { return nil }
        guard FileManager.default.fileExists(atPath: cached.url.path) else {
            removeCachedVideo(id)
            return nil
        }
        return cached
    }

    private func registerCachedVideo(id: String, url: URL, byteSize: Int) {
        if videoCache[id] != nil { removeCachedVideo(id) }
        videoCache[id] = CachedVideoFile(url: url, byteSize: byteSize)
        videoCacheOrder.append(id)
        videoCacheByteCount += byteSize
    }

    private func removeCachedVideo(_ id: String) {
        videoCacheOrder.removeAll { $0 == id }
        videoCacheDeleteWhenUnused.remove(id)
        guard let cached = videoCache.removeValue(forKey: id) else { return }
        videoCacheByteCount -= cached.byteSize
        try? FileManager.default.removeItem(at: cached.url)
    }

    /// Evicts oldest-not-in-use until the cache is within its file
    /// and byte bounds; a cache whose files are all in use stays
    /// over until a use ends and prunes again. Internal so the
    /// lease tests can drive an eviction without a download.
    func pruneVideoCache() {
        while let victim = videoCacheVictim(
            order: videoCacheOrder, uses: videoCacheUses,
            fileCount: videoCache.count, byteCount: videoCacheByteCount,
            maxFiles: Self.maxCachedVideoFiles, maxBytes: Self.maxCachedVideoBytes
        ) {
            removeCachedVideo(victim)
        }
    }

    /// One use ended: a file whose last view went is deleted now
    /// that nothing holds it, and the cache prunes back within
    /// its bounds. Internal for the lease tests, as the prune is.
    func releaseVideoCacheUse(_ id: String, prune: Bool = true) {
        let uses = (videoCacheUses[id] ?? 1) - 1
        if uses <= 0 {
            videoCacheUses[id] = nil
            if videoCacheDeleteWhenUnused.contains(id) {
                removeCachedVideo(id)
            }
        } else {
            videoCacheUses[id] = uses
        }
        if prune { pruneVideoCache() }
    }

    /// Moves a cached id to newest, so eviction takes the clip
    /// nobody has played for longest.
    private func touchVideoCache(_ id: String) {
        guard videoCache[id] != nil else { return }
        videoCacheOrder.removeAll { $0 == id }
        videoCacheOrder.append(id)
    }
}
