import Foundation

/// A card's fetched picture: `GET /v1/media/{media_id}` (task 626).
/// Behind the `card_media` version feature, listed in
/// `guarded-routes.json`: the method takes the engine's version answer
/// and sends nothing unless it lists the feature, so an older engine
/// is never probed with a route it does not have.
extension MaxClient {

    /// The most picture bytes the app accepts; the engine caps its
    /// fetch below this, so a larger answer is not a card picture.
    public static let maxCardPictureBytes = 8 * 1024 * 1024

    /// One card picture's bytes, as the engine stored them. Throws
    /// `EngineCapabilityMissing` without a request when `engine` does
    /// not list `card_media`.
    public func cardPicture(id: String, engine: VersionOut) async throws -> Data {
        try engine.require(.cardMedia)
        let data = try await performData(
            .get, path: "v1/media/\(id)",
            accept: "image/png, image/jpeg, image/gif, image/webp, image/avif"
        )
        guard data.count <= Self.maxCardPictureBytes else {
            throw MaxClientError.invalidResponse
        }
        return data
    }
}
