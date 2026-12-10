import Foundation

/// The chat cache as one JSON file in the app's Caches directory.
///
/// A thin adapter: the codec owns the format, this owns the file. Writes are atomic,
/// so a crash cannot leave a half-written cache behind.
public struct ChatCacheStore: Sendable {
    /// The one cache file's name.
    public static let fileName = "chat-cache.json"

    private let fileURL: URL

    public init(directory: URL) {
        self.fileURL = directory.appendingPathComponent(Self.fileName)
    }

    /// The store in the app's Caches directory, or nil when it is unavailable.
    public static func inCachesDirectory() -> ChatCacheStore? {
        guard let directory = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first else {
            return nil
        }
        return ChatCacheStore(directory: directory)
    }

    /// The cached chat, or nil when no cache file exists. Any other read or decode
    /// failure throws, and the session shows it.
    public func load() throws -> ChatCache? {
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return nil }
        return try decodeChatCache(Data(contentsOf: fileURL))
    }

    /// Writes the cache atomically.
    public func save(_ cache: ChatCache) throws {
        try encodeChatCache(cache).write(to: fileURL, options: .atomic)
    }
}
