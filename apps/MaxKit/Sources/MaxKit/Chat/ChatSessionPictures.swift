import Foundation

/// Fetching a message picture's bytes for `ChatSession` (task 623).
extension ChatSession {

    /// How many pictures' bytes the session keeps. A drawn picture
    /// is at most the engine's image limit, so the bound keeps a
    /// long chat's pictures from holding the whole transcript's
    /// bytes in memory; the oldest goes first.
    static var pictureCacheLimit: Int { 24 }

    /// One picture's bytes: the cache's copy when it has one, else
    /// `GET /v1/attachments/{id}`. The screen asks only while the
    /// engine lists the `attachments` feature, so this never probes
    /// an older engine with a route it does not serve.
    func pictureData(id: String) async throws -> Data {
        if let cached = pictureCache[id] {
            return cached
        }
        let data = try await client.attachmentData(id: id)
        pictureCache[id] = data
        pictureCacheOrder.append(id)
        while pictureCacheOrder.count > Self.pictureCacheLimit {
            pictureCache[pictureCacheOrder.removeFirst()] = nil
        }
        return data
    }
}
