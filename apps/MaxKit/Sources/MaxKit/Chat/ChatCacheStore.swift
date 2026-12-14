import Foundation

/// The chat cache as one JSON file in the app's Caches directory.
///
/// A thin adapter: the codec owns the format, this owns the file. Writes are atomic,
/// so a crash cannot leave a half-written cache behind.
public struct ChatCacheStore: Sendable {
    /// The one cache file's name.
    public static let fileName = "chat-cache.json"

    private let fileURL: URL
    let pendingDirectory: URL

    public init(directory: URL) {
        self.init(directory: directory, pendingRoot: directory)
    }

    private init(directory: URL, pendingRoot: URL) {
        self.fileURL = directory.appendingPathComponent(Self.fileName)
        self.pendingDirectory = pendingRoot.appendingPathComponent("PendingChat", isDirectory: true)
    }

    /// The store in a `Max` folder under the user's Caches directory, or nil when
    /// there is none. The Mac app is not sandboxed, so its Caches directory is the
    /// user's shared one and needs the folder of its own.
    public static func inCachesDirectory() -> ChatCacheStore? {
        guard let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first else {
            return nil
        }
        guard let support = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        ).first else { return nil }
        return ChatCacheStore(
            directory: caches.appendingPathComponent("Max", isDirectory: true),
            pendingRoot: support.appendingPathComponent("Max", isDirectory: true)
        )
    }

    /// The cached chat, or nil when no cache file exists. Any other read or decode
    /// failure throws, and the session shows it.
    public func load() throws -> ChatCache? {
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return nil }
        return try decodeChatCache(Data(contentsOf: fileURL))
    }

    /// Removes the cache file, as deleting the cached chat does. No file
    /// is not an error: the next start simply has no cache.
    public func remove() throws {
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return }
        try FileManager.default.removeItem(at: fileURL)
    }

    /// Deletes the cache file and every pairing's pending-message journal,
    /// for an iPhone that forgets its pairing: nothing the old Mac's chat
    /// left on this device survives. Missing files are not an error; any
    /// other failure throws.
    public func removeAll() throws {
        for url in [fileURL, pendingDirectory] where FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
    }

    /// Writes the cache atomically, creating its folder on the first save.
    public func save(_ cache: ChatCache) throws {
        try FileManager.default.createDirectory(
            at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        try encodeChatCache(cache).write(to: fileURL, options: .atomic)
    }
}
