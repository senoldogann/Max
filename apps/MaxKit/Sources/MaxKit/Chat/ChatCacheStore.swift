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
    /// Where the answers typed on notifications wait, one folder per
    /// pairing, beside the pending-message journal (task 461).
    let notificationRepliesDirectory: URL

    public init(directory: URL) {
        self.init(directory: directory, pendingRoot: directory)
    }

    private init(directory: URL, pendingRoot: URL) {
        self.fileURL = directory.appendingPathComponent(Self.fileName)
        self.pendingDirectory = pendingRoot.appendingPathComponent("PendingChat", isDirectory: true)
        self.notificationRepliesDirectory = pendingRoot.appendingPathComponent(
            NotificationReplyStore.folderName, isDirectory: true
        )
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

    /// Queue a mutation in the order the main actor requested it, including
    /// across sessions that open the same path during a reconnect.
    @MainActor
    func enqueueMutation(_ operation: @escaping @Sendable () async -> Void) -> Task<Void, Never> {
        ChatCacheMutationQueue.enqueue(file: fileURL.standardizedFileURL, operation)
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

    /// Deletes the cache file, every pairing's pending-message journal and
    /// its unsent notification replies, for an iPhone that forgets its
    /// pairing: nothing the old Mac's chat left on this device survives.
    /// Missing files are not an error; any other failure throws.
    public func removeAll() throws {
        for url in [fileURL, pendingDirectory, notificationRepliesDirectory] where FileManager.default.fileExists(atPath: url.path) {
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

/// Each cache file has one mutation chain per process. Using the path rather
/// than the session or store's identity also covers a newly constructed store
/// during Mac connection handover. Reads still see atomic file snapshots.
@MainActor
private enum ChatCacheMutationQueue {
    private struct Pending {
        let id: UUID
        let task: Task<Void, Never>
    }

    private static var pendingByFile: [URL: Pending] = [:]

    static func enqueue(
        file: URL, _ operation: @escaping @Sendable () async -> Void
    ) -> Task<Void, Never> {
        let previous = pendingByFile[file]?.task
        let id = UUID()
        let task = Task.detached(priority: .utility) {
            await previous?.value
            await operation()
        }
        pendingByFile[file] = Pending(id: id, task: task)
        Task {
            await task.value
            if pendingByFile[file]?.id == id {
                pendingByFile.removeValue(forKey: file)
            }
        }
        return task
    }
}
