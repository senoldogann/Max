import Foundation

/// The library listing: `GET /v1/library` (task 572).
///
/// The route sits behind the `library` version feature and is listed in
/// `guarded-routes.json`: the method takes the engine's version answer
/// and sends nothing unless it lists the feature, so an engine that
/// predates the route is never probed with a 404 (task 526).
extension MaxClient {

    /// The newest library items: the files the owner sent and the ones
    /// Max wrote. The engine caps `limit` at 200. Throws
    /// `EngineCapabilityMissing` without a request when `engine` does
    /// not list `library`.
    public func library(limit: Int, engine: VersionOut) async throws -> [LibraryEntry] {
        try engine.require(.library)
        return try await perform(
            .get,
            path: "v1/library",
            query: [URLQueryItem(name: "limit", value: String(limit))]
        )
    }

    /// The most thumbnail bytes the app accepts; the engine's
    /// longest edge is 768, so a larger answer is not a thumbnail.
    public static let maxThumbnailBytes = 4 * 1024 * 1024

    /// One image attachment's downscaled JPEG thumbnail, at the
    /// engine's fixed `small` (256) or `medium` (768) longest edge
    /// (task 871). Behind the `library_thumbnails` version feature,
    /// listed in `guarded-routes.json`: throws
    /// `EngineCapabilityMissing` without a request when `engine`
    /// does not list it, so an older engine is never probed with a
    /// route it does not have. An id that is not a plain attachment
    /// id is refused before any request, as in `attachmentData`.
    public func attachmentThumbnailData(
        id: String, size: LibraryThumbnailSize, engine: VersionOut
    ) async throws -> Data {
        try engine.require(.libraryThumbnails)
        guard isSafeAttachmentID(id) else { throw URLError(.badURL) }
        let path = "v1/attachments/\(id)/thumbnail"
        var request = try authorizedRequest(
            method: .get, path: path,
            query: [URLQueryItem(name: "size", value: size.rawValue)]
        )
        request.setValue("image/jpeg", forHTTPHeaderField: "Accept")
        let data = try await send(request, path: path)
        guard data.count <= Self.maxThumbnailBytes else {
            throw MaxClientError.invalidResponse
        }
        return data
    }
}

/// The engine's two fixed thumbnail sizes (task 871): the longest
/// edge a thumbnail is downscaled to, in pixels.
public enum LibraryThumbnailSize: String, Sendable {
    case small
    case medium

    /// The smallest size covering a longest edge of `maxPixelSize`.
    init(covering maxPixelSize: Int) {
        self = maxPixelSize <= 256 ? .small : .medium
    }
}
