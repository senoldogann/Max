import Foundation
import ImageIO
import XCTest
@testable import MaxKit
/// Task 893 (dot's #1043 audit): an open detail's exports
/// could act on cached bytes after deletion or unpair; every
/// export now rechecks with the engine first.
@MainActor
final class LibraryExportTests: XCTestCase {
    /// A live item exports from a fresh fetch, not the older
    /// cached bytes.
    func testALiveItemExportsFromAFreshFetch() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        try await seedCache(loader, requests, body: "stale")
        let preparer = LibraryExportPreparer(item: Self.item, loader: loader)
        let prepare = Task { await preparer.prepare() }
        try await answer(requests, status: 200, body: "fresh")
        guard case .staged(let staged) = await prepare.value else {
            return XCTFail("a live item did not export")
        }
        defer { preparer.discard() }
        XCTAssertEqual(try String(contentsOf: staged, encoding: .utf8), "fresh")
        XCTAssertEqual(preparer.stagedURL, staged)
    }
    /// A deleted item is refused despite cached bytes/preview:
    /// earlier stage dropped, cache cleared.
    func testADeletedItemsExportIsRefusedAndClearsStageAndCache() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        try await seedCache(loader, requests, body: "kept")
        loader.storeThumbnail(try Self.preview(), key: "\(Self.item.id)@1024")
        let preparer = LibraryExportPreparer(item: Self.item, loader: loader)
        let first = Task { await preparer.prepare() }
        try await answer(requests, status: 200, body: "kept")
        guard case .staged(let staged) = await first.value else {
            return XCTFail("a live item did not export")
        }
        XCTAssertTrue(FileManager.default.fileExists(atPath: staged.path))
        let second = Task { await preparer.prepare() }
        try await answer(requests, status: 404, body: #"{"detail":"not found"}"#)
        guard case .refused = await second.value else {
            return XCTFail("a deleted item exported from cache")
        }
        XCTAssertNil(preparer.stagedURL)
        XCTAssertFalse(FileManager.default.fileExists(atPath: staged.path),
                       "the staged temp file survived the refusal")
        XCTAssertTrue(loader.thumbnails.isEmpty,
                      "the cached preview survived the refusal")
        // The refusal is not a tombstone: once the engine
        // answers again, a plain load works and re-caches.
        let reload = Task { await loader.bytes(id: Self.item.id, forceRefresh: true) }
        try await answer(requests, status: 200, body: "back")
        let reloaded = await reload.value
        XCTAssertEqual(reloaded, Data("back".utf8))
    }
    /// No `attachments` feature: refused without a request.
    func testAnUnavailableEngineRefusesWithoutAsking() async throws {
        let (client, requests, host) = HeldEngine.makeEngine()
        defer { HeldEngine.release(host: host) }
        let loader = AttachmentLoader(client: client)
        let preparer = LibraryExportPreparer(item: Self.item, loader: loader)
        guard case .refused = await preparer.prepare() else {
            return XCTFail("an unavailable engine exported")
        }
        XCTAssertFalse(requests.hasArrived("GET /v1/attachments/\(Self.item.id)"),
                       "an unavailable engine was asked")
    }
    /// Task 893 review: an ordinary bytes fetch held across a
    /// revoke stores and serves nothing when its answer lands.
    func testARevokeDuringAnOrdinaryBytesFetchDropsItsAnswer() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        let load = Task { await loader.bytes(id: Self.item.id) }
        let key = "GET /v1/attachments/\(Self.item.id)"
        let heldRequest = await requests.next(key)
        let held = try XCTUnwrap(heldRequest)
        loader.revoke(id: Self.item.id)
        held.answer(status: 200, body: "late")
        let dropped = await load.value
        XCTAssertNil(dropped, "a revoked fetch served its late answer")
        // Nothing was stored: the next ask goes to the engine
        // again instead of serving the dropped bytes.
        let reload = Task { await loader.bytes(id: Self.item.id, forceRefresh: true) }
        try await answer(requests, status: 200, body: "back")
        let reloaded = await reload.value
        XCTAssertEqual(reloaded, Data("back".utf8))
    }
    /// Task 893 review: Save to Photos asks authorization before
    /// any fetch, and fetches nothing when denied or when the
    /// detail moved on during the prompt.
    func testPhotosSaveAuthorizesBeforeAnyFetch() async {
        var order: [String] = []
        let saved = await runLibraryPhotosSave(
            authorize: { order.append("authorize"); return true },
            isCurrent: { true },
            prepare: { order.append("prepare"); return URL(fileURLWithPath: "/tmp/x") },
            save: { _ in order.append("save"); return true }
        )
        XCTAssertEqual(saved, .saved)
        XCTAssertEqual(order, ["authorize", "prepare", "save"])

        var fetches = 0
        let denied = await runLibraryPhotosSave(
            authorize: { false },
            isCurrent: { true },
            prepare: { fetches += 1; return nil },
            save: { _ in false }
        )
        XCTAssertEqual(denied, .denied)
        XCTAssertEqual(fetches, 0, "a denied save fetched the item")

        let stale = await runLibraryPhotosSave(
            authorize: { true },
            isCurrent: { false },
            prepare: { fetches += 1; return nil },
            save: { _ in false }
        )
        XCTAssertEqual(stale, .noLongerCurrent)
        XCTAssertEqual(fetches, 0, "a stale detail fetched the item")
    }
    /// Task 893 review: the export's fresh GET ignores the
    /// local cache, so the engine answers the recheck.
    func testTheExportsFreshGetIgnoresTheLocalCache() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        let preparer = LibraryExportPreparer(item: Self.item, loader: loader)
        let prepare = Task { await preparer.prepare() }
        let heldRequest = await requests.next("GET /v1/attachments/\(Self.item.id)")
        let held = try XCTUnwrap(heldRequest)
        XCTAssertEqual(held.cachePolicy, .reloadIgnoringLocalCacheData)
        held.answer(status: 200, body: "fresh")
        guard case .staged = await prepare.value else {
            return XCTFail("a live item did not export")
        }
        preparer.discard()
    }
    /// Task 923: the library image viewer's Share/Save recheck
    /// through LibraryViewerExport — a live item saves fresh
    /// (Photos authorization before any fetch); a deleted item
    /// refuses both, clearing kept bytes, stage and cache.
    func testALibraryImageViewerRechecksShareAndSave() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        try await seedCache(loader, requests, body: "kept")
        let exporter = LibraryExportPreparer(item: Self.item, loader: loader)
        var refusals = 0, dismissals = 0
        var viewerBytes: Data? = Data("kept".utf8)
        let viewerExport = LibraryViewerExport(exporter: exporter) { refusals += 1 }
        let clear = { viewerBytes = nil }
        let dismiss = { dismissals += 1 }
        // Live Save: authorize first (no fetch yet), then save fresh.
        var order: [String] = []
        var saved: Data?
        let save = Task {
            await self.photosSave(viewerExport, clear: clear, dismiss: dismiss, authorize: {
                order.append("authorize")
                XCTAssertFalse(requests.hasArrived("GET /v1/attachments/\(Self.item.id)"),
                               "Save fetched before Photos authorization")
                return true
            }, save: { url in
                order.append("save")
                saved = try? Data(contentsOf: url)
                return saved != nil
            })
        }
        let arrived = await requests.next("GET /v1/attachments/\(Self.item.id)")
        let held = try XCTUnwrap(arrived)
        XCTAssertEqual(held.cachePolicy, .reloadIgnoringLocalCacheData)
        held.answer(status: 200, body: "fresh")
        let outcome = await save.value
        XCTAssertEqual(outcome, .saved)
        XCTAssertEqual(order, ["authorize", "save"])
        XCTAssertEqual(saved, Data("fresh".utf8), "Save used kept bytes, not fresh")
        let staged = try XCTUnwrap(exporter.stagedURL)
        // Deleted while open, preview cached again: Share refuses.
        loader.storeThumbnail(try Self.preview(), key: "\(Self.item.id)@1024")
        let share = Task { await viewerExport.share(clear: clear, dismiss: dismiss) }
        try await answer(requests, status: 404, body: #"{"detail":"not found"}"#)
        await share.value
        XCTAssertNil(viewerBytes, "refused Share kept the viewer's bytes")
        XCTAssertNil(exporter.stagedURL)
        XCTAssertFalse(FileManager.default.fileExists(atPath: staged.path),
                       "the staged temp file survived the refusal")
        XCTAssertTrue(loader.thumbnails.isEmpty, "the cached preview survived")
        XCTAssertEqual([refusals, dismissals], [1, 1])
        viewerBytes = Data("kept".utf8)
        let resave = Task { await self.photosSave(viewerExport, clear: clear, dismiss: dismiss,
            authorize: { true }, save: { _ in XCTFail("deleted item saved"); return false }) }
        try await answer(requests, status: 404, body: #"{"detail":"not found"}"#)
        let refusedOutcome = await resave.value
        XCTAssertEqual(refusedOutcome, .unavailable)
        XCTAssertNil(viewerBytes, "refused Save kept the viewer's bytes")
        XCTAssertNil(exporter.stagedURL)
        XCTAssertEqual([refusals, dismissals], [2, 2])
        // Bytes cache cleared too: a plain load asks again.
        let reload = Task { await loader.bytes(id: Self.item.id, forceRefresh: true) }
        try await answer(requests, status: 404, body: #"{"detail":"not found"}"#)
        let reloaded = await reload.value
        XCTAssertNil(reloaded, "the deleted item's bytes survived in cache")
    }
    /// MediaViewer's iOS library Save wiring (task 923).
    private func photosSave(
        _ viewerExport: LibraryViewerExport, clear: @escaping () -> Void,
        dismiss: @escaping () -> Void, authorize: @escaping () async -> Bool,
        save: @escaping (URL) async -> Bool
    ) async -> LibraryPhotosSaveOutcome {
        await runLibraryPhotosSave(
            authorize: authorize, isCurrent: { !viewerExport.isGone },
            prepare: { await viewerExport.prepareForSave(clear: clear, dismiss: dismiss) },
            save: save)
    }
    private func makeLoader() throws
        -> (loader: AttachmentLoader, requests: HeldRequests, host: String) {
        let (client, requests, host) = HeldEngine.makeEngine()
        let loader = AttachmentLoader(client: client)
        let json = #"{"api_version":3,"engine_version":"0.1.0","features":["attachments"]}"#
        let version = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
        loader.record(engine: version)
        return (loader, requests, host)
    }
    private func seedCache(_ loader: AttachmentLoader,
                           _ requests: HeldRequests, body: String) async throws {
        let load = Task { await loader.bytes(id: Self.item.id) }
        try await answer(requests, status: 200, body: body)
        let data = await load.value
        XCTAssertEqual(data, Data(body.utf8))
    }
    private func answer(_ requests: HeldRequests,
                        status: Int, body: String) async throws {
        let key = "GET /v1/attachments/\(Self.item.id)"
        guard let request = await requests.next(key) else {
            XCTFail("no \(key) arrived")
            throw ExportTestFailure.missingRequest
        }
        request.answer(status: status, body: body)
    }
    private enum ExportTestFailure: Error { case missingRequest }
    private static func preview() throws -> CGImage {
        let context = try XCTUnwrap(CGContext(
            data: nil, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue))
        return try XCTUnwrap(context.makeImage())
    }
    private static let item = LibraryEntry(
        id: "att-1", kind: .file, source: .you, name: "one.txt",
        contentType: "text/plain", size: 4,
        createdAt: Date(timeIntervalSince1970: 0), conversationID: "chat-1"
    )
}
