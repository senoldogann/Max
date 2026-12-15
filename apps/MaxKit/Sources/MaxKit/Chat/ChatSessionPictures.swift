import Foundation

/// Fetching a message picture's bytes for `ChatSession` (task 623).
extension ChatSession {

    /// The loader the transcript hands its pictures: present only
    /// while the engine lists the `attachments` version feature, so
    /// before the version check answers, and on an engine without
    /// it, a picture is its placeholder and no bytes are requested.
    var pictureLoader: ChatPictureLoader? {
        guard engineHasAttachments == true else { return nil }
        return { [self] id in try await self.pictureData(id: id) }
    }

    /// One picture's bytes: the cache's copy when it has one, else
    /// `GET /v1/attachments/{id}`. Two views asking for the same id
    /// while it is in flight share one request. An id that is not a
    /// plain attachment id is refused before any request.
    func pictureData(id: String) async throws -> Data {
        guard isSafeAttachmentID(id) else { throw URLError(.badURL) }
        if let cached = pictureCache.hit(id) {
            return cached
        }
        if let pending = pictureLoads[id] {
            return try await pending.value
        }
        let client = self.client
        let load = Task { try await client.attachmentData(id: id) }
        pictureLoads[id] = load
        do {
            let data = try await load.value
            pictureLoads[id] = nil
            pictureCache.insert(data, for: id)
            return data
        } catch {
            pictureLoads[id] = nil
            throw error
        }
    }

    /// Drops every cached picture's bytes: on a memory warning, and
    /// when the session shuts down. A picture on screen keeps its own
    /// decoded thumbnail; the next viewer open fetches again.
    public func clearPictureCache() {
        pictureCache.removeAll()
    }
}
