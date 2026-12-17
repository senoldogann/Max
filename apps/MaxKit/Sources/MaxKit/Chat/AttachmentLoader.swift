import Foundation
import ImageIO
import Observation

/// Loads message attachments through the authenticated client and
/// keeps them for the session (task 574).
///
/// Owned by `ChatSession`, like `CardImageLoader`: bound to that
/// session's client, so a reconnect's new session never serves a
/// file fetched with the old pairing's token. The engine's version
/// answer is recorded as the session learns it; until it lists
/// `attachments` nothing is requested and bubbles draw their
/// placeholder. Raw bytes and thumbnails are each cached under a
/// byte cap, oldest first out, and thumbnails decode from those
/// bytes off the main actor. A video is never held in memory: it
/// downloads to a temporary file (see
/// `AttachmentLoaderVideo.swift`) leased to the view playing it
/// and deleted when the last such view goes; its poster frame
/// caches like a thumbnail and is only ever
/// drawn from a clip already on disk. A failure is remembered
/// briefly, so a missing file is not re-asked on every scroll, and
/// never shows as an error in the bubble.
@MainActor
@Observable
public final class AttachmentLoader {
    let client: MaxClient
    /// The last version answer the session recorded; nil before the
    /// first one, when no file may be asked for yet.
    private(set) var engine: VersionOut?
    var thumbnails: [String: CGImage] = [:]
    /// Cached thumbnail keys oldest first, for eviction under the
    /// estimated-byte cap.
    private var thumbnailOrder: [String] = []
    private var cachedThumbnailByteCount = 0
    private var thumbnailTasks: [String: (task: Task<CGImage?, Never>, generation: Int)] = [:]
    var thumbnailFailedAt: [String: Date] = [:]
    private var bytesCache: [String: Data] = [:]
    /// Cached ids oldest first, for eviction under the byte cap.
    private var bytesOrder: [String] = []
    private var cachedByteCount = 0
    private var bytesTasks: [String: (task: Task<Data?, Never>, generation: Int)] = [:]
    private var bytesFailedAt: [String: Date] = [:]
    // The video session cache and its in-flight downloads, worked
    // by the extension in `AttachmentLoaderVideo.swift`; internal
    // only so that file can reach them.
    var videoCache: [String: CachedVideoFile] = [:]
    /// Cached video ids oldest first, for eviction.
    var videoCacheOrder: [String] = []
    var videoCacheByteCount = 0
    /// Poster draws in flight per cached id, plus the hand-outs a
    /// finished download's waiters are owed; eviction never takes
    /// a file in use.
    var videoCacheUses: [String: Int] = [:]
    /// Cached ids whose last playing view went: the file is deleted
    /// as soon as its uses reach zero, as the spec says a video's
    /// temporary file goes with its view (task 646).
    var videoCacheDeleteWhenUnused: Set<String> = []
    var videoDownloads: [String: VideoDownload] = [:]
    var videoFailedAt: [String: Date] = [:]
    /// Ids revoked as gone/unpaired (task 893), and a revoke
    /// count per id so a fresh fetch spots a revoke landing
    /// during it. A fetch the engine answers clears the id.
    var revokedIDs: Set<String> = []
    var revokeGenerations: [String: Int] = [:]
    var posterTasks: [String: (task: Task<CGImage?, Never>, generation: Int)] = [:]
    /// This session's video cache directory, removed with the
    /// loader; created on the first download, not before.
    let videoCacheDirectory = FileManager.default.temporaryDirectory
        .appendingPathComponent("max-video-cache-\(UUID().uuidString)", isDirectory: true)

    /// How long a failed load stays failed before a view may ask
    /// again: the engine may store the file meanwhile.
    static let failureMemory: TimeInterval = 60
    /// The most raw attachment bytes kept for the session. A file
    /// larger than the whole cap is served but never kept.
    static let maxCachedBytes = 25 * 1024 * 1024
    /// The most decoded thumbnail bytes kept for the session,
    /// estimated at four bytes a pixel. A thumbnail larger than
    /// the whole cap is served but never kept.
    static let maxCachedThumbnailBytes = 16 * 1024 * 1024
    /// The video file cache's bounds: at most two clips and about
    /// 500 MiB together, oldest not in use out first.
    static let maxCachedVideoFiles = 2
    static let maxCachedVideoBytes = 500 * 1024 * 1024

    init(client: MaxClient) {
        self.client = client
    }

    // Isolated, as in `SystemReplyAudioSession`: the directory is
    // main-actor state a nonisolated deinit may not read.
    isolated deinit {
        try? FileManager.default.removeItem(at: videoCacheDirectory)
    }

    /// Records the engine's version answer, as the session's start
    /// and watch learn it.
    func record(engine: VersionOut) {
        self.engine = engine
    }

    /// Whether attachments may be asked for at all, for a view
    /// deciding whether to start a load.
    var isAvailable: Bool {
        engine?.supports(.attachments) == true
    }

    /// One attachment's bytes, as the engine stored them, or nil
    /// while they load, when they cannot be had, or when the
    /// engine does not list `attachments`. Concurrent asks share
    /// one request. `forceRefresh` bypasses the failure memory,
    /// for the viewer's retry after a failed load; bytes already
    /// cached are still served as they are.
    func bytes(id: String, forceRefresh: Bool = false) async -> Data? {
        pruneExpiredFailures()
        if let cached = bytesCache[id] {
            touchBytes(id)
            return cached
        }
        let generation = revokeGenerations[id] ?? 0
        if let shared = bytesTasks[id] {
            let data = await shared.task.value
            return (revokeGenerations[id] ?? 0) == shared.generation ? data : nil
        }
        if forceRefresh {
            bytesFailedAt[id] = nil
        } else if recentlyFailed(bytesFailedAt[id]) {
            return nil
        }
        guard isAvailable else { return nil }
        let client = self.client
        let task = Task<Data?, Never> {
            try? await client.attachmentData(id: id)
        }
        bytesTasks[id] = (task, generation)
        let data = await task.value
        bytesTasks[id] = nil
        // A revoke landed during the fetch: its late answer is
        // dropped, never stored or served (task 893 review).
        guard (revokeGenerations[id] ?? 0) == generation else { return nil }
        if let data {
            // Engine answered: item is live, earlier revoke ends.
            revokedIDs.remove(id)
            storeBytes(data, id: id)
            bytesFailedAt[id] = nil
        } else {
            bytesFailedAt[id] = .now
        }
        return data
    }

    /// Bytes fetched from the engine now, never cache or failure
    /// memory (task 893): the library export's recheck. Success
    /// replaces the cache; failure, or a revoke landing during
    /// the fetch, drops everything cached for the id.
    func freshBytes(id: String) async -> Data? {
        guard isAvailable else { revoke(id: id); return nil }
        revokedIDs.remove(id)
        let generation = revokeGenerations[id] ?? 0
        let data = try? await client.attachmentData(id: id, fresh: true)
        guard let data, (revokeGenerations[id] ?? 0) == generation else {
            revoke(id: id)
            bytesFailedAt[id] = .now
            return nil
        }
        evictBytes(id: id)
        evictThumbnails(id: id)
        storeBytes(data, id: id)
        bytesFailedAt[id] = nil
        return data
    }

    /// Drops cached bytes for `id` (for `revoke(id:)`).
    func evictBytes(id: String) {
        if let kept = bytesCache.removeValue(forKey: id) {
            cachedByteCount -= kept.count
        }
        bytesOrder.removeAll { $0 == id }
    }

    /// Drops cached thumbnails/poster for `id` (`id@size`,
    /// `id@poster`), so its preview cannot be drawn again.
    func evictThumbnails(id: String) {
        for key in Array(thumbnails.keys) where key.hasPrefix("\(id)@") {
            if let kept = thumbnails.removeValue(forKey: key) {
                cachedThumbnailByteCount -= estimatedThumbnailBytes(kept)
            }
            thumbnailOrder.removeAll { $0 == key }
        }
    }

    /// One image attachment decoded and downsampled to a longest
    /// side of `maxPixelSize` pixels, or nil while it loads, when
    /// it cannot be had or drawn, or when the engine does not list
    /// `attachments`. Cached per id and size; concurrent asks
    /// share one decode, and the bytes behind it come from the
    /// same cache `bytes(id:)` keeps, so opening the viewer after
    /// the bubble showed costs no second fetch. With
    /// `preferEngineThumbnail` (the library grid, task 871) an
    /// engine listing `library_thumbnails` is asked for its
    /// downscaled JPEG first, so the grid never downloads a full
    /// original; any failure there falls back to the original
    /// bytes, which also covers a format the engine cannot
    /// thumbnail but this build can draw.
    func thumbnail(
        id: String, maxPixelSize: Int, preferEngineThumbnail: Bool = false
    ) async -> CGImage? {
        pruneExpiredFailures()
        let key = "\(id)@\(maxPixelSize)"
        if let thumbnail = thumbnails[key] {
            touchThumbnail(key)
            return thumbnail
        }
        let generation = revokeGenerations[id] ?? 0
        if let shared = thumbnailTasks[key] {
            let thumbnail = await shared.task.value
            return (revokeGenerations[id] ?? 0) == shared.generation ? thumbnail : nil
        }
        if recentlyFailed(thumbnailFailedAt[key]) { return nil }
        guard isAvailable else { return nil }
        // The engine thumbnail is asked for only when the recorded
        // version answer lists it; an older engine keeps the
        // original-bytes path and is never probed (task 871).
        let engineThumbnail: (client: MaxClient, engine: VersionOut)? =
            if preferEngineThumbnail, bytesCache[id] == nil, let engine,
                engine.supports(.libraryThumbnails)
            {
                (client, engine)
            } else {
                nil
            }
        let task = Task<CGImage?, Never> { [weak self] in
            if let engineThumbnail,
                let data = try? await engineThumbnail.client
                    .attachmentThumbnailData(
                        id: id,
                        size: LibraryThumbnailSize(covering: maxPixelSize),
                        engine: engineThumbnail.engine
                    )
            {
                // Decoded outside the `if` condition: a trailing
                // closure there does not parse.
                let picture = await Task.detached(priority: .userInitiated) {
                    cardThumbnail(data, maxPixelSize: maxPixelSize)
                }.value
                if let picture { return picture }
            }
            guard let self, let data = await self.bytes(id: id) else { return nil }
            return await Task.detached(priority: .userInitiated) {
                cardThumbnail(data, maxPixelSize: maxPixelSize)
            }.value
        }
        thumbnailTasks[key] = (task, generation)
        let thumbnail = await task.value
        thumbnailTasks[key] = nil
        guard (revokeGenerations[id] ?? 0) == generation else { return nil }
        if let thumbnail {
            storeThumbnail(thumbnail, key: key)
            thumbnailFailedAt[key] = nil
        } else if !revokedIDs.contains(id) {
            // A nil from a fetch a revoke invalidated is not a
            // failure to remember for a minute (task 893 review).
            thumbnailFailedAt[key] = .now
        }
        return thumbnail
    }

    /// Drops failure entries past their memory, so the dictionaries
    /// hold only recent failures however many ids scroll by.
    func pruneExpiredFailures() {
        let cutoff = Date.now.addingTimeInterval(-Self.failureMemory)
        bytesFailedAt = bytesFailedAt.filter { $0.value > cutoff }
        thumbnailFailedAt = thumbnailFailedAt.filter { $0.value > cutoff }
        videoFailedAt = videoFailedAt.filter { $0.value > cutoff }
    }

    /// A thumbnail's estimated decoded size, four bytes a pixel,
    /// clamped so a hostile dimension cannot overflow the count.
    private func estimatedThumbnailBytes(_ thumbnail: CGImage) -> Int {
        let pixels = thumbnail.width.multipliedReportingOverflow(by: thumbnail.height)
        guard !pixels.overflow else { return Int.max }
        let bytes = pixels.partialValue.multipliedReportingOverflow(by: 4)
        return bytes.overflow ? Int.max : bytes.partialValue
    }

    /// Keeps `thumbnail` under the estimated-byte cap, evicting
    /// oldest first, as `storeBytes` keeps raw bytes. Storing a
    /// key already kept only refreshes its place.
    func storeThumbnail(_ thumbnail: CGImage, key: String) {
        let byteCount = estimatedThumbnailBytes(thumbnail)
        guard byteCount <= Self.maxCachedThumbnailBytes else { return }
        if let kept = thumbnails[key] {
            cachedThumbnailByteCount -= estimatedThumbnailBytes(kept)
            thumbnailOrder.removeAll { $0 == key }
        }
        thumbnails[key] = thumbnail
        thumbnailOrder.append(key)
        cachedThumbnailByteCount += byteCount
        while cachedThumbnailByteCount > Self.maxCachedThumbnailBytes,
            let oldest = thumbnailOrder.first
        {
            thumbnailOrder.removeFirst()
            if let evicted = thumbnails.removeValue(forKey: oldest) {
                cachedThumbnailByteCount -= estimatedThumbnailBytes(evicted)
            }
        }
    }

    /// Moves a cached thumbnail key to newest, so eviction takes
    /// the picture nobody has looked at for longest.
    func touchThumbnail(_ key: String) {
        thumbnailOrder.removeAll { $0 == key }
        thumbnailOrder.append(key)
    }

    func recentlyFailed(_ failedAt: Date?) -> Bool {
        guard let failedAt else { return false }
        return Date.now.timeIntervalSince(failedAt) < Self.failureMemory
    }

    /// Keeps `data` under the byte cap, evicting oldest first. A
    /// file larger than the whole cap is not kept. Storing an id
    /// already kept (two waiters on one request) only refreshes
    /// its place, so the byte count never double-counts.
    private func storeBytes(_ data: Data, id: String) {
        guard data.count <= Self.maxCachedBytes else { return }
        if let kept = bytesCache[id] {
            cachedByteCount -= kept.count
            bytesOrder.removeAll { $0 == id }
        }
        bytesCache[id] = data
        bytesOrder.append(id)
        cachedByteCount += data.count
        while cachedByteCount > Self.maxCachedBytes, let oldest = bytesOrder.first {
            bytesOrder.removeFirst()
            if let evicted = bytesCache.removeValue(forKey: oldest) {
                cachedByteCount -= evicted.count
            }
        }
    }

    /// Moves a cached id to newest, so eviction takes the file
    /// nobody has looked at for longest.
    private func touchBytes(_ id: String) {
        bytesOrder.removeAll { $0 == id }
        bytesOrder.append(id)
    }
}

/// The temp-file extension a downloaded video carries: the
/// container its name declares (`.m4v` kept), MP4 for anything
/// else, so a name the engine stored loosely still opens.
func videoFileExtension(name: String) -> String {
    switch (name as NSString).pathExtension.lowercased() {
    case "mov": "mov"
    case "m4v": "m4v"
    default: "mp4"
    }
}
