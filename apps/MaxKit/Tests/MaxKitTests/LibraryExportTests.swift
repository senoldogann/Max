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
        let saveTap = viewerExport.presentation
        let save = Task {
            await self.photosSave(viewerExport, presentation: saveTap, clear: clear, dismiss: dismiss, authorize: {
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
        let tap = viewerExport.presentation
        let share = Task { await viewerExport.share(presentation: tap, clear: clear, dismiss: dismiss) }
        try await answer(requests, status: 404, body: #"{"detail":"not found"}"#)
        await share.value
        XCTAssertNil(viewerBytes, "refused Share kept the viewer's bytes")
        XCTAssertNil(exporter.stagedURL)
        XCTAssertFalse(FileManager.default.fileExists(atPath: staged.path),
                       "the staged temp file survived the refusal")
        XCTAssertTrue(loader.thumbnails.isEmpty, "the cached preview survived")
        XCTAssertEqual([refusals, dismissals], [1, 1])
        viewerBytes = Data("kept".utf8)
        let resaveTap = viewerExport.presentation
        let resave = Task { await self.photosSave(viewerExport, presentation: resaveTap, clear: clear, dismiss: dismiss,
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
        _ viewerExport: LibraryViewerExport, presentation: UUID?, clear: @escaping () -> Void,
        dismiss: @escaping () -> Void, authorize: @escaping () async -> Bool,
        save: @escaping (URL) async -> Bool
    ) async -> LibraryPhotosSaveOutcome {
        return await runLibraryPhotosSave(
            authorize: authorize,
            isCurrent: { viewerExport.isCurrent(presentation) },
            prepare: {
                await viewerExport.prepareForSave(
                    presentation: presentation, clear: clear, dismiss: dismiss)
            },
            save: save)
    }
    /// Task 923: a viewer video shares through the recheck —
    /// lease released first, live clip stages fresh, deleted
    /// clip is refused and clears kept clip and poster.
    func testAViewerVideoSharesFreshThenRefusesOnceDeleted() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        let lease = try await seedPlayingVideo(loader)
        let exporter = LibraryExportPreparer(item: Self.videoItem, loader: loader)
        guard case .unavailable = await exporter.prepare() else {
            return XCTFail("an in-use clip exported without releasing playback")
        }
        let viewerExport = LibraryViewerExport(exporter: exporter) {}
        let share = Task {
            await viewerExport.share(
                presentation: viewerExport.presentation,
                releasePlayback: { lease.release() }, clear: {}, dismiss: {})
        }
        try await answer(requests, id: Self.videoItem.id, status: 200, body: "fresh-video")
        await share.value
        let staged = try XCTUnwrap(exporter.stagedURL)
        XCTAssertEqual(try String(contentsOf: staged, encoding: .utf8), "fresh-video")
        XCTAssertFalse(FileManager.default.fileExists(atPath: lease.url.path),
                       "the playing clip's file survived the recheck")
        // The viewer reloads on the fresh clip; then it is deleted.
        let reloaded = await loader.videoFile(id: Self.videoItem.id, name: Self.videoItem.name)
        let playing = try XCTUnwrap(reloaded)
        loader.storeThumbnail(try Self.preview(), key: "\(Self.videoItem.id)@poster")
        var refused = false
        let reshared = Task {
            await viewerExport.share(
                presentation: viewerExport.presentation,
                releasePlayback: { playing.release() }, clear: {}, dismiss: { refused = true })
        }
        try await answer(
            requests, id: Self.videoItem.id, status: 404, body: #"{"detail":"not found"}"#)
        await reshared.value
        XCTAssertTrue(refused, "a deleted video exported from the viewer")
        XCTAssertNil(exporter.stagedURL)
        XCTAssertNil(loader.videoCache[Self.videoItem.id], "the kept clip survived")
        XCTAssertTrue(loader.thumbnails.isEmpty, "the poster survived")
    }
    /// Task 923 part 3 (dot's review of #1110): an action from a
    /// presentation that closed and reopened does nothing in the
    /// new one — a late refusal neither clears nor closes it, and
    /// a late staged file is discarded, never presented or saved.
    func testAStalePresentationsActionDoesNothingAfterReopen() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        let exporter = LibraryExportPreparer(item: Self.item, loader: loader)
        var refusals = 0, dismissals = 0, clears = 0
        let viewerExport = LibraryViewerExport(exporter: exporter) { refusals += 1 }
        let clear = { clears += 1 }
        let dismiss = { dismissals += 1 }
        // Share in presentation A; close and reopen as B mid-fetch.
        viewerExport.viewerAppeared()
        let tap = viewerExport.presentation
        let share = Task { await viewerExport.share(presentation: tap, clear: clear, dismiss: dismiss) }
        let arrived = await requests.next("GET /v1/attachments/\(Self.item.id)")
        let held = try XCTUnwrap(arrived)
        viewerExport.viewerDisappeared(shareSheetUp: false)
        viewerExport.viewerAppeared()
        held.answer(status: 404, body: #"{"detail":"not found"}"#)
        await share.value
        XCTAssertEqual([refusals, dismissals, clears], [0, 0, 0],
                       "a stale refusal acted on the reopened viewer")
        XCTAssertNil(viewerExport.caption)
        // Save in presentation B; close and reopen as C mid-fetch.
        let presentation = viewerExport.presentation
        let save = Task {
            await viewerExport.prepareForSave(
                presentation: presentation, clear: clear, dismiss: dismiss)
        }
        let arrivedAgain = await requests.next("GET /v1/attachments/\(Self.item.id)")
        let heldAgain = try XCTUnwrap(arrivedAgain)
        viewerExport.viewerDisappeared(shareSheetUp: false)
        viewerExport.viewerAppeared()
        heldAgain.answer(status: 200, body: "fresh")
        let staged = await save.value
        XCTAssertNil(staged, "a stale save staged into the reopened viewer")
        XCTAssertNil(exporter.stagedURL, "the stale stage was kept")
        XCTAssertEqual([refusals, dismissals, clears], [0, 0, 0])
        XCTAssertNil(viewerExport.caption)
    }
    /// Tasks 954/958: tap identity survives close/reopen timing;
    /// both ordinary modal orders and a temporary cover keep it,
    /// a real close behind the sheet ends it at the reopen, and
    /// stale taps and dismissals stay inert.
    func testTapIdentityAndShareSheetDismissal() async throws {
        let (loader, requests, host) = try makeLoader()
        defer { HeldEngine.release(host: host) }
        let exporter = LibraryExportPreparer(item: Self.item, loader: loader)
        var refusals = 0, dismissals = 0, reloads = 0
        let viewerExport = LibraryViewerExport(exporter: exporter) { refusals += 1 }
        let clear = {}
        let dismiss = { dismissals += 1 }
        // Tap, then close and reopen before the task starts.
        viewerExport.viewerAppeared()
        let staleTap = viewerExport.presentation
        viewerExport.viewerDisappeared(shareSheetUp: false)
        viewerExport.viewerAppeared()
        await viewerExport.share(
            presentation: staleTap, reload: { reloads += 1 }, clear: clear, dismiss: dismiss)
        XCTAssertFalse(requests.hasArrived("GET /v1/attachments/\(Self.item.id)"),
                       "a tap from a closed presentation fetched")
        XCTAssertEqual([refusals, dismissals, reloads], [0, 0, 0])
        // Live share; sheet covers it a moment, viewer returns.
        let live = viewerExport.presentation
        let share = Task {
            await viewerExport.share(presentation: live, clear: clear, dismiss: dismiss)
        }
        try await answer(requests, status: 200, body: "one")
        await share.value
        XCTAssertNotNil(exporter.stagedURL)
        func reshare(_ body: String) async throws {
            let task = Task {
                await viewerExport.share(presentation: live, clear: clear, dismiss: dismiss)
            }
            try await answer(requests, status: 200, body: body)
            await task.value
        }
        // Order (a): the viewer returns, then the sheet dismisses.
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.viewerAppeared(known: live)
        XCTAssertEqual(viewerExport.presentation, live, "momentary cover minted a new identity")
        viewerExport.shareSheetDismissed(presentation: live)
        XCTAssertEqual(viewerExport.presentation, live)
        // Order (b): the sheet dismisses, then the viewer returns.
        try await reshare("b")
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.shareSheetDismissed(presentation: live)
        viewerExport.viewerAppeared(known: live)
        XCTAssertEqual(viewerExport.presentation, live, "sheet-first dismissal minted a new identity")
        // A temporary cover, then the dismissal, then the return.
        try await reshare("c")
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.viewerAppeared(known: live)
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.shareSheetDismissed(presentation: live)
        viewerExport.viewerAppeared(known: live)
        XCTAssertEqual(viewerExport.presentation, live, "temporary cover minted a new identity")
        // Really closed behind the sheet: armed actions inert,
        // the reopen is fresh, a late dismissal is inert.
        try await reshare("d")
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.shareSheetDismissed(presentation: live)
        XCTAssertFalse(viewerExport.isCurrent(live), "armed identity still acted")
        viewerExport.viewerAppeared()
        let reopened = viewerExport.presentation
        XCTAssertNotNil(reopened)
        XCTAssertNotEqual(reopened, live)
        viewerExport.shareSheetDismissed(presentation: live)
        XCTAssertEqual(viewerExport.presentation, reopened, "a stale dismissal acted after reopen")
        // Old callback inert; Share again stages fresh bytes.
        await viewerExport.share(
            presentation: live, reload: { reloads += 1 }, clear: clear, dismiss: dismiss)
        XCTAssertFalse(requests.hasArrived("GET /v1/attachments/\(Self.item.id)"),
                       "an old callback fetched in the reopened viewer")
        XCTAssertEqual([refusals, dismissals, reloads], [0, 0, 0])
        let reshared = Task {
            await viewerExport.share(presentation: reopened, clear: clear, dismiss: dismiss)
        }
        try await answer(requests, status: 200, body: "two")
        await reshared.value
        let staged = try XCTUnwrap(exporter.stagedURL)
        XCTAssertEqual(try String(contentsOf: staged, encoding: .utf8), "two")
        exporter.discard()
        // Reverse order: dismissal before disappear is still a
        // real close; no stuck flag on reopen.
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.viewerAppeared(known: reopened)
        let beforeReverse = viewerExport.presentation
        viewerExport.shareSheetDismissed(presentation: beforeReverse)
        viewerExport.viewerDisappeared(shareSheetUp: true)
        XCTAssertNil(viewerExport.presentation, "reverse-order dismissal kept identity")
        viewerExport.viewerAppeared()
        XCTAssertNotEqual(viewerExport.presentation, beforeReverse)
        let panelToken = viewerExport.viewerAppeared()
        func savePanel(_ body: String) async throws {
            let task = Task {
                await viewerExport.prepareForSave(
                    presentation: panelToken, clear: clear, dismiss: dismiss)
            }
            try await answer(requests, status: 200, body: body)
            _ = await task.value
        }
        try await savePanel("panel")
        viewerExport.shareSheetDismissed(presentation: panelToken)
        try await savePanel("panel again")
        viewerExport.viewerDisappeared(shareSheetUp: true)
        viewerExport.shareSheetDismissed(presentation: panelToken)
        viewerExport.viewerAppeared(known: panelToken)
        XCTAssertEqual(viewerExport.presentation, panelToken,
                       "second save panel minted a new identity")
        // Video: one teardown; lease released at the real close.
        let lease = try await seedPlayingVideo(loader)
        let videoExport = LibraryViewerExport(
            exporter: LibraryExportPreparer(item: Self.videoItem, loader: loader)) {}
        var teardowns = 0
        let videoToken = videoExport.viewerAppeared()
        let videoShare = Task {
            await videoExport.share(
                presentation: videoToken,
                releasePlayback: { teardowns += 1; lease.release() },
                clear: {}, dismiss: {})
        }
        try await answer(requests, id: Self.videoItem.id, status: 200, body: "clip")
        await videoShare.value
        let reloadLease = try await seedPlayingVideo(loader)
        XCTAssertTrue(FileManager.default.fileExists(atPath: reloadLease.url.path))
        videoExport.viewerDisappeared(shareSheetUp: true)
        videoExport.shareSheetDismissed(presentation: videoToken)
        let videoReopened = videoExport.viewerAppeared()
        XCTAssertNotEqual(videoReopened, videoToken)
        XCTAssertEqual(teardowns, 1, "playback tore down twice")
        videoExport.exporter.discard()
        reloadLease.release() // the closed view's teardown
        XCTAssertFalse(FileManager.default.fileExists(atPath: reloadLease.url.path),
                       "the lease survived the real close")
        videoExport.shareSheetDismissed(presentation: videoToken)
        XCTAssertEqual(videoExport.presentation, videoReopened)
    }
    /// A kept clip leased to a playing viewer.
    private func seedPlayingVideo(_ loader: AttachmentLoader) async throws -> VideoFileLease {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".mp4")
        try Data("kept-video".utf8).write(to: url)
        loader.videoCache[Self.videoItem.id] = CachedVideoFile(url: url, byteSize: 10)
        loader.videoCacheOrder.append(Self.videoItem.id)
        loader.videoCacheByteCount += 10
        let leased = await loader.videoFile(id: Self.videoItem.id, name: Self.videoItem.name)
        return try XCTUnwrap(leased)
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
        try await answer(requests, id: Self.item.id, status: status, body: body)
    }
    private func answer(_ requests: HeldRequests, id: String,
                        status: Int, body: String) async throws {
        let key = "GET /v1/attachments/\(id)"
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
    /// A UUID, as the engine issues: the video download refuses any
    /// other id before it sends a request.
    private static let videoItem = LibraryEntry(
        id: "6f1c2d3e-0000-4000-8000-000000000001", kind: .media, source: .you, name: "clip.mp4",
        contentType: "video/mp4", size: 10,
        createdAt: Date(timeIntervalSince1970: 0), conversationID: "chat-1"
    )
    private static let item = LibraryEntry(
        id: "att-1", kind: .file, source: .you, name: "one.txt",
        contentType: "text/plain", size: 4,
        createdAt: Date(timeIntervalSince1970: 0), conversationID: "chat-1"
    )
}
