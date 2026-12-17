import Foundation
import ImageIO
import XCTest
@testable import MaxKit

/// Task 871 slice 2: the library grid asks an engine listing
/// `library_thumbnails` for its downscaled JPEG instead of
/// downloading the full original, and keeps the original-bytes
/// path for an older engine or a thumbnail the engine refuses.
@MainActor
final class LibraryThumbnailTests: XCTestCase {
    private static let id = "att-1"
    private static var thumbnailKey: String {
        "GET /v1/attachments/\(id)/thumbnail"
    }
    private static var originalKey: String { "GET /v1/attachments/\(id)" }

    /// The feature listed: one thumbnail request at the size
    /// covering the grid's 512, and no original download.
    func testTheGridAsksForTheEngineThumbnail() async throws {
        let (loader, requests, host) = try makeLoader(features: [
            "attachments", "library_thumbnails",
        ])
        defer { HeldEngine.release(host: host) }
        let load = Task {
            await loader.thumbnail(
                id: Self.id, maxPixelSize: 512, preferEngineThumbnail: true
            )
        }
        let heldRequest = await requests.next(Self.thumbnailKey)
        let held = try XCTUnwrap(heldRequest)
        XCTAssertEqual(held.query, "size=medium")
        held.answer(status: 200, data: try Self.pngData())
        let picture = await load.value
        XCTAssertNotNil(picture)
        XCTAssertFalse(
            requests.hasArrived(Self.originalKey),
            "the grid downloaded the original beside the thumbnail"
        )
    }

    /// No feature: the thumbnail route is never probed and the
    /// original bytes draw the tile, as before slice 2.
    func testAnOlderEngineIsNeverProbedForAThumbnail() async throws {
        let (loader, requests, host) = try makeLoader(features: ["attachments"])
        defer { HeldEngine.release(host: host) }
        let load = Task {
            await loader.thumbnail(
                id: Self.id, maxPixelSize: 512, preferEngineThumbnail: true
            )
        }
        let heldRequest = await requests.next(Self.originalKey)
        let held = try XCTUnwrap(heldRequest)
        held.answer(status: 200, data: try Self.pngData())
        let picture = await load.value
        XCTAssertNotNil(picture)
        XCTAssertFalse(
            requests.hasArrived(Self.thumbnailKey),
            "an engine without the feature was probed for a thumbnail"
        )
    }

    /// The engine refuses the thumbnail (a format it cannot
    /// downscale): the original bytes still draw the tile.
    func testARefusedThumbnailFallsBackToTheOriginal() async throws {
        let (loader, requests, host) = try makeLoader(features: [
            "attachments", "library_thumbnails",
        ])
        defer { HeldEngine.release(host: host) }
        let load = Task {
            await loader.thumbnail(
                id: Self.id, maxPixelSize: 512, preferEngineThumbnail: true
            )
        }
        let refusedRequest = await requests.next(Self.thumbnailKey)
        let refused = try XCTUnwrap(refusedRequest)
        refused.answer(status: 415, body: #"{"detail":"no thumbnail"}"#)
        let heldRequest = await requests.next(Self.originalKey)
        let held = try XCTUnwrap(heldRequest)
        held.answer(status: 200, data: try Self.pngData())
        let picture = await load.value
        XCTAssertNotNil(picture)
    }

    private func makeLoader(
        features: [String]
    ) throws -> (loader: AttachmentLoader, requests: HeldRequests, host: String) {
        let (client, requests, host) = HeldEngine.makeEngine()
        let loader = AttachmentLoader(client: client)
        let listed = features.map { "\"\($0)\"" }.joined(separator: ",")
        let json =
            "{\"api_version\":3,\"engine_version\":\"0.1.0\","
            + "\"features\":[\(listed)]}"
        let version = try JSONDecoder().decode(
            VersionOut.self, from: Data(json.utf8)
        )
        loader.record(engine: version)
        return (loader, requests, host)
    }

    /// A solid 40x25 PNG, made with ImageIO like the loader reads.
    private static func pngData() throws -> Data {
        let context = try XCTUnwrap(
            CGContext(
                data: nil, width: 40, height: 25, bitsPerComponent: 8,
                bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
            ))
        context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: 40, height: 25))
        let image = try XCTUnwrap(context.makeImage())
        let data = NSMutableData()
        let destination = try XCTUnwrap(
            CGImageDestinationCreateWithData(
                data as CFMutableData, "public.png" as CFString, 1, nil
            ))
        CGImageDestinationAddImage(destination, image, nil)
        XCTAssertTrue(CGImageDestinationFinalize(destination))
        return data as Data
    }
}
