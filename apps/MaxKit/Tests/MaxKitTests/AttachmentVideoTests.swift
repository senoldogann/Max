import Foundation
import XCTest

@testable import MaxKit

/// Task 574 patch B: the video slice's pure rules — the limits
/// wire, the picked-by-URL form, the chip and journal round-trip,
/// the split message totals, and preparation's refusals. The export
/// itself needs a real clip and is covered end to end, not here.
final class AttachmentVideoTests: XCTestCase {

    private func version(limitsJSON: String) throws -> VersionOut {
        let json = """
            {"api_version":3,"engine_version":"0.1.0",
             "features":["attachments"],"attachment_limits":\(limitsJSON)}
            """
        return try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
    }

    private var limitsWithoutVideo: String {
        """
        {"max_per_message":5,"max_message_bytes":20971520,
         "max_message_pdf_pages":100,"max_upload_bytes":20971520,
         "image_max_edge_px":2048,"image_max_bytes":5242880,
         "image_media_types":["image/jpeg"],
         "pdf_max_bytes":20971520,"pdf_max_pages":100,
         "text_max_bytes":5242880,"text_suffixes":[".txt"]}
        """
    }

    func testLimitsDecodeWithVideoFields() throws {
        let limits = try XCTUnwrap(try version(limitsJSON: """
            {"max_per_message":5,"max_message_bytes":20971520,
             "max_message_pdf_pages":100,"max_upload_bytes":209715200,
             "image_max_edge_px":2048,"image_max_bytes":5242880,
             "image_media_types":["image/jpeg"],
             "pdf_max_bytes":20971520,"pdf_max_pages":100,
             "text_max_bytes":5242880,"text_suffixes":[".txt"],
             "video_max_bytes":209715200,
             "video_media_types":["video/mp4","video/quicktime"]}
            """).attachmentLimits)
        XCTAssertEqual(limits.videoMaxBytes, 209_715_200)
        XCTAssertEqual(limits.videoMediaTypes, ["video/mp4", "video/quicktime"])
        let preparation = AttachmentPreparationLimits(limits)
        XCTAssertEqual(preparation.videoMaxBytes, 209_715_200)
        XCTAssertEqual(preparation.videoMediaTypes, ["video/mp4", "video/quicktime"])
    }

    func testLimitsDecodeWithoutVideoFieldsMeanNoVideo() throws {
        // An engine that predates video publishes limits without
        // video fields; they decode as nil and preparation takes
        // no video at all. The fallback table is only for limits
        // that have not arrived (patch B review, H4).
        let limits = try XCTUnwrap(try version(limitsJSON: limitsWithoutVideo).attachmentLimits)
        XCTAssertNil(limits.videoMaxBytes)
        XCTAssertNil(limits.videoMediaTypes)
        let preparation = AttachmentPreparationLimits(limits)
        XCTAssertEqual(preparation.videoMaxBytes, 0)
        XCTAssertEqual(preparation.videoMediaTypes, [])
        XCTAssertEqual(
            AttachmentPreparationLimits(nil).videoMaxBytes, 200 * 1024 * 1024
        )
        XCTAssertEqual(
            AttachmentPreparationLimits(nil).videoMediaTypes,
            ["video/mp4", "video/quicktime"]
        )
    }

    func testPickedAttachmentCarriesSourceURL() throws {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + ".mp4")
        try Data(repeating: 7, count: 1234).write(to: url)
        defer { try? FileManager.default.removeItem(at: url) }
        let picked = PickedAttachment(name: "clip.mp4", data: Data(), sourceURL: url)
        XCTAssertEqual(picked.sourceURL, url)
        XCTAssertEqual(picked.byteSize, 1234)
        // The in-memory form is unchanged, source absent.
        let inMemory = PickedAttachment(name: "notes.txt", data: Data("hi".utf8))
        XCTAssertNil(inMemory.sourceURL)
        XCTAssertEqual(inMemory.byteSize, 2)
    }

    func testVideoNameRules() {
        XCTAssertEqual(videoContentType(name: "clip.mp4"), "video/mp4")
        XCTAssertEqual(videoContentType(name: "clip.MOV"), "video/quicktime")
        XCTAssertEqual(videoContentType(name: "clip.m4v"), "video/mp4")
        XCTAssertNil(videoContentType(name: "notes.txt"))
        let limits = AttachmentPreparationLimits.fallback
        XCTAssertEqual(attachmentKindHint(name: "a.mp4", limits: limits), .video)
        XCTAssertEqual(attachmentKindHint(name: "a.mov", limits: limits), .video)
        XCTAssertEqual(attachmentKindHint(name: "a.m4v", limits: limits), .video)
        XCTAssertEqual(attachmentKindHint(name: "a.zip", limits: limits), .unknown(""))
        XCTAssertEqual(videoFileExtension(name: "clip.mov"), "mov")
        XCTAssertEqual(videoFileExtension(name: "clip.mp4"), "mp4")
        XCTAssertEqual(videoFileExtension(name: "clip.m4v"), "m4v")
        XCTAssertEqual(videoFileExtension(name: "clip"), "mp4")
    }

    func testVideoChipSendRuleAndJournalRoundTrip() throws {
        var chip = PendingAttachment(
            id: UUID(), name: "clip.mp4", kind: .video, byteSize: 100,
            state: .uploading(progress: 0.5)
        )
        XCTAssertFalse(composerDraftCanSend(text: "", attachments: [chip]))
        chip.state = .ready
        XCTAssertTrue(composerDraftCanSend(text: "", attachments: [chip]))
        // The journal and the optimistic bubble carry the kind as
        // the string the engine stores, and it reads back as video.
        let journal = PendingChatAttachment(chip)
        XCTAssertEqual(journal.kind, "video")
        var post = PendingChatSend(
            id: UUID(), conversationID: "a", text: "", date: Date(timeIntervalSince1970: 1),
            spokenLanguage: nil, dictated: false
        )
        post.attachments = [journal]
        let decoded = try JSONDecoder().decode(
            PendingChatSend.self, from: JSONEncoder().encode(post)
        )
        XCTAssertEqual(decoded, post)
        let restored = try XCTUnwrap(decoded.attachments?.first)
        XCTAssertEqual(ChatAttachment(restored).kind, .video)
        XCTAssertEqual(PendingAttachment(restored).kind, .video)
        XCTAssertTrue(PendingAttachment(restored).isReady)
        XCTAssertEqual(ChatAttachment(chip).kind, .video)
    }

    func testMessageTotalsSplitVideoFromOtherKinds() {
        let limits = AttachmentPreparationLimits.fallback
        let video = (kind: AttachmentKind.video, byteSize: 150 * 1024 * 1024)
        let pdf = (kind: AttachmentKind.pdf, byteSize: 20 * 1024 * 1024)
        // A large clip rides beside a full message of files.
        XCTAssertNil(attachmentTotalLimitExceeded([video, pdf], limits: limits))
        // Videos together pass their own ceiling.
        XCTAssertEqual(
            attachmentTotalLimitExceeded([video, video], limits: limits),
            limits.videoMaxBytes
        )
        // Other kinds together pass the message total.
        XCTAssertEqual(
            attachmentTotalLimitExceeded([pdf, pdf], limits: limits),
            limits.maxMessageBytes
        )
    }

    func testUploadFailureTextNamesTheKindsLimit() {
        let limits = AttachmentPreparationLimits.fallback
        let error = MaxClientError.http(statusCode: 413, body: "")
        XCTAssertEqual(
            attachmentUploadFailureText(error, limits: limits, kind: .video),
            AttachmentPreparationFailure.tooLarge(
                limitBytes: limits.videoMaxBytes
            ).ownerText
        )
        XCTAssertEqual(
            attachmentUploadFailureText(error, limits: limits, kind: .pdf),
            AttachmentPreparationFailure.tooLarge(
                limitBytes: limits.pdfMaxBytes
            ).ownerText
        )
        // An image's 413 names the image ceiling, not the upload one.
        XCTAssertEqual(
            attachmentUploadFailureText(error, limits: limits, kind: .image),
            AttachmentPreparationFailure.tooLarge(
                limitBytes: limits.imageMaxBytes
            ).ownerText
        )
        XCTAssertEqual(
            attachmentUploadFailureText(error, limits: limits, kind: .text),
            AttachmentPreparationFailure.tooLarge(
                limitBytes: limits.textMaxBytes
            ).ownerText
        )
    }

    func testPreparedVideoByteSizeComesFromTheFile() {
        let prepared = PreparedAttachment(
            name: "clip.mp4", kind: .video, data: Data(),
            contentType: "video/mp4",
            fileURL: URL(fileURLWithPath: "/tmp/clip.mp4"), fileByteSize: 42
        )
        XCTAssertEqual(prepared.byteSize, 42)
    }

    private func tempFile(name: String, bytes: Int) throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + "-" + name)
        try Data(repeating: 3, count: bytes).write(to: url)
        return url
    }

    func testPreparationRefusesOversizeAndUnsupportedVideo() async throws {
        var limits = AttachmentPreparationLimits.fallback
        limits.videoMaxBytes = 4
        let clip = try tempFile(name: "clip.mp4", bytes: 10)
        defer { try? FileManager.default.removeItem(at: clip) }
        // Over the limit is no longer refused on source size: the
        // re-encode ladder gets its chance, and bytes with no video
        // track are refused there for what they are (AVFoundation
        // reports them as unreadable or as having no video track,
        // depending on the OS), never as too large and never
        // prepared.
        let oversize = await preparePickedAttachment(
            PickedAttachment(name: "clip.mp4", data: Data(), sourceURL: clip),
            limits: limits
        )
        switch oversize {
        case .success:
            XCTFail("bytes that are not a video prepared as one")
        case .failure(.tooLarge):
            XCTFail("a source over the limit was refused on its size")
        case .failure(.unsupported), .failure(.unreadable):
            break
        }
        // An engine with no video ceiling takes no video at all.
        limits.videoMaxBytes = 0
        let unsupported = await preparePickedAttachment(
            PickedAttachment(name: "clip.mp4", data: Data(), sourceURL: clip),
            limits: limits
        )
        XCTAssertEqual(unsupported, .failure(.unsupported))
    }

    func testPreparationRefusesBytesThatAreNotAVideo() async throws {
        // Named a clip, holding no video track: refused, whatever
        // the exact failure the export reports.
        let clip = try tempFile(name: "clip.mp4", bytes: 64)
        defer { try? FileManager.default.removeItem(at: clip) }
        let result = await preparePickedAttachment(
            PickedAttachment(name: "clip.mp4", data: Data(), sourceURL: clip),
            limits: .fallback
        )
        if case .success = result {
            XCTFail("bytes that are not a video prepared as one")
        }
    }

    func testPreparationReadsANonVideoByURL() async throws {
        let notes = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString + "-notes.txt")
        try Data("hello\n".utf8).write(to: notes)
        defer { try? FileManager.default.removeItem(at: notes) }
        let result = await preparePickedAttachment(
            PickedAttachment(name: "notes.txt", data: Data(), sourceURL: notes),
            limits: .fallback
        )
        XCTAssertEqual(try result.get().kind, .text)
        XCTAssertEqual(try result.get().data, Data("hello\n".utf8))
    }

    /// An `ftyp` header declaring `brand`.
    private func ftypHeader(brand: String) -> Data {
        var data = Data([0, 0, 0, 24])
        data += Data("ftyp".utf8)
        data += Data(brand.utf8)
        data += Data(repeating: 0, count: 4)  // minor version
        data += Data("isom".utf8)  // one compatible brand
        return data
    }

    func testContainerComesFromTheFtypBrand() {
        XCTAssertEqual(
            videoBrandContentType(header: ftypHeader(brand: "isom"), fileSize: 100),
            "video/mp4"
        )
        // The M4V brands the engine accepts are MP4.
        for brand in ["M4V ", "M4VH", "M4VP"] {
            XCTAssertEqual(
                videoBrandContentType(header: ftypHeader(brand: brand), fileSize: 100),
                "video/mp4", brand
            )
        }
        XCTAssertEqual(
            videoBrandContentType(header: ftypHeader(brand: "qt  "), fileSize: 100),
            "video/quicktime"
        )
        // Audio, still-image and unknown brands are not video, and a
        // box claiming more than the file holds is not trusted.
        for brand in ["M4A ", "heic", "avif", "3gp4", "zzzz"] {
            XCTAssertNil(
                videoBrandContentType(header: ftypHeader(brand: brand), fileSize: 100),
                brand
            )
        }
        XCTAssertNil(videoBrandContentType(header: ftypHeader(brand: "isom"), fileSize: 10))
        XCTAssertNil(videoBrandContentType(header: Data(repeating: 3, count: 24), fileSize: 100))
        XCTAssertNil(videoBrandContentType(header: Data(), fileSize: 0))
    }

    func testExportPlanLadder() {
        let both: Set<String> = ["video/mp4", "video/quicktime"]
        func kinds(_ plan: [VideoExportPlanAttempt]) -> [VideoExportPresetKind] {
            plan.map(\.kind)
        }
        // Fits, branded, no metadata track: passthrough, then ladder.
        XCTAssertEqual(
            kinds(videoExportPlan(
                sourceSize: 10, limitBytes: 100, brandContentType: "video/quicktime",
                hasMetadataTrack: false, acceptedMediaTypes: both
            )),
            [.passthrough, .highest, .medium, .low]
        )
        // Over the limit: no passthrough, the full re-encode ladder.
        XCTAssertEqual(
            kinds(videoExportPlan(
                sourceSize: 200, limitBytes: 100, brandContentType: "video/mp4",
                hasMetadataTrack: false, acceptedMediaTypes: both
            )),
            [.highest, .medium, .low]
        )
        // A metadata track never passes through, however small.
        XCTAssertEqual(
            kinds(videoExportPlan(
                sourceSize: 10, limitBytes: 100, brandContentType: "video/mp4",
                hasMetadataTrack: true, acceptedMediaTypes: both
            )),
            [.highest, .medium, .low]
        )
        // No accepted brand: re-encode only; no accepted type: nothing.
        XCTAssertEqual(
            kinds(videoExportPlan(
                sourceSize: 10, limitBytes: 100, brandContentType: nil,
                hasMetadataTrack: false, acceptedMediaTypes: both
            )),
            [.highest, .medium, .low]
        )
        XCTAssertTrue(videoExportPlan(
            sourceSize: 10, limitBytes: 100, brandContentType: "video/mp4",
            hasMetadataTrack: false, acceptedMediaTypes: []
        ).isEmpty)
        // The passthrough container is the brand's, not the name's.
        let plan = videoExportPlan(
            sourceSize: 10, limitBytes: 100, brandContentType: "video/quicktime",
            hasMetadataTrack: false, acceptedMediaTypes: both
        )
        XCTAssertEqual(plan.first?.contentType, "video/quicktime")
        XCTAssertEqual(plan.first?.pathExtension, "mov")
    }

    func testLocationMetadataNames() {
        let location: [(String?, String?, String?, String?)] = [
            ("mdta/com.apple.quicktime.location.ISO6709", nil, nil, nil),
            ("udta/\u{00A9}xyz", nil, nil, nil),
            (nil, "\u{00A9}xyz", "com.apple.quicktime.udta", nil),
            (nil, "gps", nil, nil),
            ("com.apple.quicktime.gps", nil, nil, nil),
            (nil, "coordinate", nil, nil),
            (nil, nil, nil, "+37.331800-122.031200/"),
            (nil, "title", nil, "+37.3318-122.0312+010.000/"),
        ]
        for (identifier, key, keySpace, value) in location {
            XCTAssertTrue(isLocationMetadata(
                identifier: identifier, key: key, keySpace: keySpace, value: value
            ), "\(identifier ?? key ?? value ?? "")")
        }
        // Plain user-data items are not location.
        XCTAssertFalse(isLocationMetadata(
            identifier: "udta/\u{00A9}nam", key: "\u{00A9}nam",
            keySpace: "com.apple.quicktime.udta", value: "Holiday"
        ))
        XCTAssertFalse(isLocationMetadata(
            identifier: nil, key: "encoder", keySpace: nil, value: "Lavf60"
        ))
        // A FourCC key decodes with its \u{00A9} intact.
        XCTAssertEqual(metadataKeyText(NSNumber(value: 0xA978_797A)), "\u{00A9}xyz")
        XCTAssertEqual(metadataKeyText("title"), "title")
        XCTAssertNil(metadataKeyText(nil))
    }

    func testVideoCacheEvictionPicksOldestNotInUse() {
        // Within both bounds: no victim.
        XCTAssertNil(videoCacheVictim(
            order: ["a", "b"], uses: [:], fileCount: 2, byteCount: 10,
            maxFiles: 2, maxBytes: 100
        ))
        // A third file evicts the oldest.
        XCTAssertEqual(videoCacheVictim(
            order: ["a", "b", "c"], uses: [:], fileCount: 3, byteCount: 10,
            maxFiles: 2, maxBytes: 100
        ), "a")
        // The oldest in use is skipped for the next oldest.
        XCTAssertEqual(videoCacheVictim(
            order: ["a", "b", "c"], uses: ["a": 1], fileCount: 3, byteCount: 10,
            maxFiles: 2, maxBytes: 100
        ), "b")
        // Over the byte bound with everything in use: no victim yet.
        XCTAssertNil(videoCacheVictim(
            order: ["a", "b"], uses: ["a": 1, "b": 2], fileCount: 2,
            byteCount: 600, maxFiles: 2, maxBytes: 500
        ))
    }

    @MainActor
    func testPosterNeverDownloadsAndForceRefreshIsAccepted() async {
        let loader = AttachmentLoader(client: MaxClient(
            baseURL: URL(string: "http://127.0.0.1:9")!, deviceToken: "test",
            session: .shared, diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 10)
        ))
        // Nothing cached and no engine answer: the poster is nil
        // without a download, and a forced video ask is nil too.
        let poster = await loader.cachedVideoPoster(id: UUID().uuidString)
        XCTAssertNil(poster)
        let named = await loader.videoPoster(id: UUID().uuidString, name: "clip.mp4")
        XCTAssertNil(named)
        let file = await loader.videoFile(
            id: UUID().uuidString, name: "clip.mp4", forceRefresh: true
        )
        XCTAssertNil(file)
    }
}
