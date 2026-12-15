import Foundation

/// The picture bytes a chat session keeps (task 623), bounded by
/// bytes rather than by count: a picture can be up to the engine's
/// 5 MB image limit, so a count bound alone could hold a hundred
/// megabytes on an iPhone. The least recently used picture goes
/// first; a hit makes a picture the most recent again. A picture
/// larger than the whole budget is not kept at all. A pure value, so
/// eviction is tested without a session.
package struct ChatPictureCache: Sendable {
    /// The default budget: 32 MB of encoded bytes.
    package static let defaultByteLimit = 32 << 20

    package let byteLimit: Int
    package private(set) var entries: [String: Data] = [:]
    /// Ids from least to most recently used.
    package private(set) var order: [String] = []
    package private(set) var totalBytes = 0

    package init(byteLimit: Int = ChatPictureCache.defaultByteLimit) {
        self.byteLimit = byteLimit
    }

    /// The cached bytes for `id`, marking it the most recently used.
    package mutating func hit(_ id: String) -> Data? {
        guard let data = entries[id] else { return nil }
        order.removeAll { $0 == id }
        order.append(id)
        return data
    }

    /// Keeps `data` for `id` as the most recently used, then drops the
    /// least recently used until the total fits the budget.
    package mutating func insert(_ data: Data, for id: String) {
        remove(id)
        guard data.count <= byteLimit else { return }
        entries[id] = data
        order.append(id)
        totalBytes += data.count
        while totalBytes > byteLimit, let oldest = order.first {
            remove(oldest)
        }
    }

    package mutating func removeAll() {
        entries = [:]
        order = []
        totalBytes = 0
    }

    private mutating func remove(_ id: String) {
        guard let old = entries.removeValue(forKey: id) else { return }
        order.removeAll { $0 == id }
        totalBytes -= old.count
    }
}
