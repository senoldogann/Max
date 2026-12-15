import Foundation
import ImageIO
import XCTest
@testable import MaxKit

/// Task 574: the attachment wire shapes. A message keeps its words
/// whatever its attachments do — an absent field is none, a kind
/// from a newer engine reads openly, and a malformed element drops
/// out alone.
final class AttachmentWireTests: XCTestCase {

    private func message(_ attachmentsJSON: String?) throws -> MessageOut {
        let field = attachmentsJSON.map { ",\"attachments\":\($0)" } ?? ""
        let json = """
            {"id":"0123456789abcdef0123456789abcdef","conversation_id":"c1",
             "role":"user","text":"Here","created_at":"2026-12-14T08:30:00Z",
             "failure":null\(field)}
            """
        return try JSONDecoder().decode(MessageOut.self, from: Data(json.utf8))
    }

    func testEveryKindDecodesIncludingVideoAndUnknown() throws {
        let decoded = try message(
            """
            [{"id":"a1","kind":"image","name":"photo.jpg","byte_size":10,
              "width":800,"height":600},
             {"id":"a2","kind":"pdf","name":"report.pdf","byte_size":20,
              "width":null,"height":null},
             {"id":"a3","kind":"text","name":"notes.md","byte_size":30},
             {"id":"a4","kind":"video","name":"clip.mp4","byte_size":40,
              "width":1280,"height":720},
             {"id":"a5","kind":"audio","name":"voice.m4a","byte_size":50}]
            """
        )
        XCTAssertEqual(
            decoded.attachments.map(\.kind),
            [.image, .pdf, .text, .video, .unknown("audio")]
        )
        XCTAssertEqual(decoded.attachments.first?.byteSize, 10)
        XCTAssertEqual(decoded.attachments.first?.width, 800)
        XCTAssertNil(decoded.attachments[1].width)
        XCTAssertTrue(decoded.attachments[4].kind.isUnknown)
        XCTAssertEqual(decoded.attachments[4].kind.rawValue, "audio")
    }

    func testAbsentOrNullAttachmentsDecodeAsNone() throws {
        XCTAssertEqual(try message(nil).attachments, [])
        XCTAssertEqual(try message("null").attachments, [])
        XCTAssertEqual(try message("[]").attachments, [])
    }

    func testMalformedElementsDropWithoutFailingTheMessage() throws {
        let decoded = try message(
            """
            [{"id":"a1","kind":"image","name":"photo.jpg","byte_size":10},
             {"id":"a2","kind":"pdf","byte_size":20},
             "not an attachment",
             {"id":"a4","kind":"text","name":"notes.md","byte_size":"30"},
             null]
            """
        )
        XCTAssertEqual(decoded.text, "Here")
        XCTAssertEqual(decoded.attachments.map(\.id), ["a1"])
    }

    func testAttachmentsEncodeAlwaysAndRoundTrip() throws {
        let original = try message(
            """
            [{"id":"a1","kind":"audio","name":"voice.m4a","byte_size":50,
              "width":null,"height":null}]
            """
        )
        let data = try JSONEncoder().encode(original)
        let text = String(decoding: data, as: UTF8.self)
        XCTAssertTrue(text.contains("\"attachments\""))
        XCTAssertTrue(text.contains("\"byte_size\":50"))
        XCTAssertEqual(try JSONDecoder().decode(MessageOut.self, from: data), original)

        let bare = try message(nil)
        let bareText = String(
            decoding: try JSONEncoder().encode(bare), as: UTF8.self
        )
        XCTAssertTrue(bareText.contains("\"attachments\":[]"))
    }

    func testVersionAnswerCarriesLimitsAndFeature() throws {
        let json = """
            {"api_version":3,"engine_version":"0.1.0","chat_queue":true,
             "features":["attachments"],
             "attachment_limits":{
               "max_per_message":5,"max_message_bytes":20971520,
               "max_message_pdf_pages":100,"max_upload_bytes":20971520,
               "image_max_edge_px":2048,"image_max_bytes":5242880,
               "image_media_types":["image/jpeg","image/png"],
               "pdf_max_bytes":20971520,"pdf_max_pages":100,
               "text_max_bytes":5242880,
               "text_suffixes":[".csv",".json",".md",".markdown",".txt"]}}
            """
        let version = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
        XCTAssertTrue(version.supports(.attachments))
        let limits = try XCTUnwrap(version.attachmentLimits)
        XCTAssertEqual(limits.maxPerMessage, 5)
        XCTAssertEqual(limits.maxMessageBytes, 20_971_520)
        XCTAssertEqual(limits.maxMessagePDFPages, 100)
        XCTAssertEqual(limits.maxUploadBytes, 20_971_520)
        XCTAssertEqual(limits.imageMaxEdgePx, 2048)
        XCTAssertEqual(limits.imageMaxBytes, 5_242_880)
        XCTAssertEqual(limits.imageMediaTypes, ["image/jpeg", "image/png"])
        XCTAssertEqual(limits.pdfMaxBytes, 20_971_520)
        XCTAssertEqual(limits.pdfMaxPages, 100)
        XCTAssertEqual(limits.textMaxBytes, 5_242_880)
        XCTAssertEqual(limits.textSuffixes, [".csv", ".json", ".md", ".markdown", ".txt"])
    }

    func testVersionAnswerWithoutLimitsDecodes() throws {
        let json = #"{"api_version":3,"engine_version":"0.1.0","features":[]}"#
        let version = try JSONDecoder().decode(VersionOut.self, from: Data(json.utf8))
        XCTAssertFalse(version.supports(.attachments))
        XCTAssertNil(version.attachmentLimits)
    }

    func testMalformedLimitsDecodeAsNilWithoutFailingTheVersion() throws {
        // A limits object this build cannot read (a field of the
        // wrong type, a missing field, not an object at all) must
        // never fail the version answer every connect depends on.
        for limits in [
            #"{"max_per_message":"5"}"#, #"{"max_per_message":5}"#,
            #""many""#, "42",
        ] {
            let json = """
                {"api_version":3,"engine_version":"0.1.0",
                 "features":["attachments"],"attachment_limits":\(limits)}
                """
            let version = try JSONDecoder().decode(
                VersionOut.self, from: Data(json.utf8)
            )
            XCTAssertTrue(version.supports(.attachments))
            XCTAssertNil(version.attachmentLimits)
        }
    }

    func testMappingAndCacheRoundTripKeepAttachments() throws {
        let stored = try message(
            """
            [{"id":"a1","kind":"image","name":"photo.jpg","byte_size":10,
              "width":800,"height":600},
             {"id":"a2","kind":"audio","name":"voice.m4a","byte_size":50}]
            """
        )
        let mapped = try chatMessage(from: stored)
        XCTAssertEqual(
            mapped.attachments,
            [
                ChatAttachment(
                    id: "a1", kind: .image, name: "photo.jpg", byteSize: 10,
                    width: 800, height: 600
                ),
                ChatAttachment(
                    id: "a2", kind: .unknown("audio"), name: "voice.m4a",
                    byteSize: 50, width: nil, height: nil
                ),
            ]
        )
        // Back through the cache form, as a finished run is saved.
        let cached = messageOut(from: mapped, conversationID: "c1")
        XCTAssertEqual(cached.attachments, stored.attachments)

        let cache = ChatCache(
            version: ChatCache.currentVersion, scope: "pairing-a",
            conversationID: "c1", messages: [stored],
            savedAt: Date(timeIntervalSince1970: 1_796_870_400)
        )
        XCTAssertEqual(try decodeChatCache(encodeChatCache(cache)), cache)
    }

    func testFilenameHeaderPercentEncodesLikeTheEngineDecodes() {
        // The engine strict-unquotes the header, so everything
        // outside the unreserved set travels encoded, non-ASCII
        // letters included.
        XCTAssertEqual(attachmentFilenameHeader("photo.jpg"), "photo.jpg")
        XCTAssertEqual(attachmentFilenameHeader("my photo.jpg"), "my%20photo.jpg")
        XCTAssertEqual(attachmentFilenameHeader("a/b\\c.txt"), "a%2Fb%5Cc.txt")
        XCTAssertEqual(
            attachmentFilenameHeader("görüşme.pdf"),
            "g%C3%B6r%C3%BC%C5%9Fme.pdf"
        )
    }

    // Preparation refusals and sizing live here beside the wire
    // shapes until they grow a file of their own.

    func testPreparationRefusesEmptyData() {
        // Empty bytes are the picker's unreadable/oversize marker.
        XCTAssertEqual(
            prepareAttachment(
                PickedAttachment(name: "notes.txt", data: Data()),
                limits: .fallback
            ),
            .failure(.unreadable)
        )
    }

    func testPreparationDoesNotUpscaleASmallImage() throws {
        let png = try XCTUnwrap(Self.pngData(width: 40, height: 25))
        let prepared = try prepareAttachment(
            PickedAttachment(name: "small.png", data: png), limits: .fallback
        ).get()
        XCTAssertEqual(prepared.width, 40)
        XCTAssertEqual(prepared.height, 25)
    }

    func testPreparationStepsEdgeDownBeforeRefusingTooLarge() throws {
        // Noise compresses badly: at the full edge no quality fits
        // a small byte limit, so the edge steps down until it does
        // instead of refusing the picture outright.
        var limits = AttachmentPreparationLimits.fallback
        limits.imageMaxBytes = 12_000
        let png = try XCTUnwrap(Self.noisyPNGData(width: 512, height: 512))
        let prepared = try prepareAttachment(
            PickedAttachment(name: "noise.png", data: png), limits: limits
        ).get()
        XCTAssertLessThanOrEqual(prepared.data.count, 12_000)
        XCTAssertLessThan(try XCTUnwrap(prepared.width), 512)
    }

    /// A solid PNG of the given size, made with ImageIO like the
    /// preparation code reads it.
    private static func pngData(width: Int, height: Int) -> Data? {
        guard let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        ) else { return nil }
        context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        return context.makeImage().flatMap { pngData($0) }
    }

    /// A PNG of deterministic noise, which JPEG cannot squeeze.
    private static func noisyPNGData(width: Int, height: Int) -> Data? {
        var pixels = [UInt8](repeating: 0, count: width * height * 4)
        var state: UInt32 = 0x1234_5678
        for index in pixels.indices {
            state = state &* 1_664_525 &+ 1_013_904_223
            pixels[index] = UInt8(truncatingIfNeeded: state >> 24)
        }
        guard let context = CGContext(
            data: &pixels, width: width, height: height, bitsPerComponent: 8,
            bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        ) else { return nil }
        return context.makeImage().flatMap { pngData($0) }
    }

    private static func pngData(_ image: CGImage) -> Data? {
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(
            data as CFMutableData, "public.png" as CFString, 1, nil
        ) else { return nil }
        CGImageDestinationAddImage(destination, image, nil)
        guard CGImageDestinationFinalize(destination) else { return nil }
        return data as Data
    }

    func testPostedMessageBodyNamesItsFields() throws {
        let body = CreateMessageWithAttachmentsRequest(
            text: "",
            messageID: "01234567-89ab-cdef-0123-456789abcdef",
            attachmentIDs: ["aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"]
        )
        let data = try JSONEncoder().encode(body)
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: data) as? [String: Any]
        )
        XCTAssertEqual(object["text"] as? String, "")
        XCTAssertEqual(
            object["message_id"] as? String, "01234567-89ab-cdef-0123-456789abcdef"
        )
        XCTAssertEqual(
            object["attachment_ids"] as? [String],
            ["aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"]
        )
    }
}
