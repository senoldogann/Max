import Foundation
import ImageIO
import Observation

/// Loads card pictures through the authenticated client and keeps the
/// decoded thumbnails for the session (task 626).
///
/// Owned by `ChatSession`, like the live browser model: bound to that
/// session's client, so a reconnect's new session never serves a
/// picture fetched with the old pairing's token. The engine's version
/// answer is recorded as the session learns it; until it lists
/// `card_media` nothing is requested and cards draw their letter
/// tile. A failure is remembered briefly, so a missing picture is not
/// re-asked on every scroll, and never shows as an error on the card.
@MainActor
@Observable
public final class CardImageLoader {
    private let client: MaxClient
    /// The last version answer the session recorded; nil before the
    /// first one, when no picture may be asked for yet.
    private(set) var engine: VersionOut?
    private var pictures: [String: CGImage] = [:]
    private var inFlight: [String: Task<CGImage?, Never>] = [:]
    private var failedAt: [String: Date] = [:]

    /// How long a failed picture stays failed before a view may ask
    /// again: the engine may store it meanwhile.
    static let failureMemory: TimeInterval = 60
    /// The thumbnail's longest side in pixels: the tile is at most
    /// 72 pt, so this covers every display scale with room to spare.
    nonisolated static let maxPixelSize = 512

    init(client: MaxClient) {
        self.client = client
    }

    /// Records the engine's version answer, as the session's start
    /// and watch learn it.
    func record(engine: VersionOut) {
        self.engine = engine
    }

    /// Whether pictures may be asked for at all, for a view deciding
    /// whether to start a load.
    var isAvailable: Bool {
        engine?.supports(.cardMedia) == true
    }

    /// The picture for one media id, decoded and downsampled, or nil
    /// while it loads, when it cannot be had, or when the engine does
    /// not list `card_media`. Concurrent asks share one request.
    func picture(id: String) async -> CGImage? {
        if let picture = pictures[id] { return picture }
        if let task = inFlight[id] { return await task.value }
        if let failed = failedAt[id], Date.now.timeIntervalSince(failed) < Self.failureMemory {
            return nil
        }
        guard let engine, engine.supports(.cardMedia) else { return nil }
        let client = self.client
        let task = Task<CGImage?, Never> {
            guard let data = try? await client.cardPicture(id: id, engine: engine) else {
                return nil
            }
            return await Task.detached(priority: .userInitiated) {
                cardThumbnail(data)
            }.value
        }
        inFlight[id] = task
        let picture = await task.value
        inFlight[id] = nil
        if let picture {
            pictures[id] = picture
            failedAt[id] = nil
        } else {
            failedAt[id] = .now
        }
        return picture
    }
}

/// One picture's thumbnail, decoded off the main actor, its longest
/// side at most `maxPixelSize` pixels (a card tile by default; an
/// attachment bubble asks for its own size). Nil when the bytes are
/// not a picture this build can draw; an animated picture gives its
/// first frame.
func cardThumbnail(
    _ data: Data, maxPixelSize: Int = CardImageLoader.maxPixelSize
) -> CGImage? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
    // A small file can declare enormous dimensions; refuse before
    // decoding rather than letting a page spend the device's memory.
    // No reported dimensions refuse too: the bound cannot be checked,
    // and a picture ImageIO cannot measure is not one to decode.
    guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil)
        as? [CFString: Any],
        let width = properties[kCGImagePropertyPixelWidth] as? Int,
        let height = properties[kCGImagePropertyPixelHeight] as? Int,
        // Sides first, in order: a non-positive or oversized side
        // refuses before the product is ever formed, so hostile
        // dimensions cannot overflow it.
        width > 0, height > 0,
        width <= 8192, height <= 8192, width * height <= 40_000_000
    else { return nil }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceThumbnailMaxPixelSize: maxPixelSize,
        kCGImageSourceShouldCacheImmediately: true,
    ]
    return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
}
