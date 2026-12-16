import Foundation
import XCTest

@testable import MaxKit

/// Task 646: a playing clip's lease. The hand-out used to release
/// its cache use before returning, so a later download could evict
/// the file under the player, and no view ever deleted the
/// temporary file the spec says goes with the view.
final class AttachmentVideoLeaseTests: XCTestCase {

    @MainActor
    private func loaderWithCachedClips(
        _ ids: [String]
    ) throws -> (AttachmentLoader, [String: URL]) {
        let loader = AttachmentLoader(client: MaxClient(
            baseURL: URL(string: "http://127.0.0.1:9")!, deviceToken: "test",
            session: .shared, diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 10)
        ))
        var urls: [String: URL] = [:]
        for id in ids {
            let url = FileManager.default.temporaryDirectory
                .appendingPathComponent(UUID().uuidString + ".mp4")
            try Data(repeating: 3, count: 10).write(to: url)
            urls[id] = url
            loader.videoCache[id] = CachedVideoFile(url: url, byteSize: 10)
            loader.videoCacheOrder.append(id)
            loader.videoCacheByteCount += 10
        }
        return (loader, urls)
    }

    @MainActor
    func testLeaseHoldsAgainstEvictionAndReleaseDeletesTheFile() async throws {
        let (loader, urls) = try loaderWithCachedClips(["a", "b"])
        defer {
            for url in urls.values {
                try? FileManager.default.removeItem(at: url)
            }
        }
        let leased = await loader.videoFile(id: "a", name: "a.mp4")
        let lease = try XCTUnwrap(leased)
        XCTAssertEqual(lease.url, urls["a"])
        XCTAssertEqual(loader.videoCacheUses["a"], 1)

        // A third clip lands over the two-file bound: the leased
        // oldest is skipped and the next oldest goes instead.
        let third = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".mp4")
        try Data(repeating: 3, count: 10).write(to: third)
        defer { try? FileManager.default.removeItem(at: third) }
        loader.videoCache["c"] = CachedVideoFile(url: third, byteSize: 10)
        loader.videoCacheOrder.append("c")
        loader.videoCacheByteCount += 10
        loader.pruneVideoCache()
        XCTAssertTrue(FileManager.default.fileExists(atPath: lease.url.path))
        XCTAssertFalse(
            FileManager.default.fileExists(atPath: try XCTUnwrap(urls["b"]).path)
        )
        XCTAssertTrue(FileManager.default.fileExists(atPath: third.path))

        // The view goes: the temporary file is deleted with it,
        // and releasing again does nothing.
        lease.release()
        XCTAssertFalse(FileManager.default.fileExists(atPath: lease.url.path))
        XCTAssertNil(loader.videoCache["a"])
        lease.release()
        XCTAssertNil(loader.videoCacheUses["a"])
    }

    @MainActor
    func testReleaseWaitsForAnotherUseAndANewerLeaseKeepsTheFile() async throws {
        let (loader, urls) = try loaderWithCachedClips(["a"])
        let url = try XCTUnwrap(urls["a"])
        defer { try? FileManager.default.removeItem(at: url) }

        // A poster draw holds the file beside the playing view:
        // the view going does not delete it mid-draw.
        let leased = await loader.videoFile(id: "a", name: "a.mp4")
        let lease = try XCTUnwrap(leased)
        loader.videoCacheUses["a", default: 0] += 1
        lease.release()
        XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))

        // A newer view leases it before the draw ends: the pending
        // deletion is cancelled, and only that lease's release
        // deletes the file.
        let renewed = await loader.videoFile(id: "a", name: "a.mp4")
        let newer = try XCTUnwrap(renewed)
        loader.releaseVideoCacheUse("a")
        XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
        newer.release()
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
    }
}
