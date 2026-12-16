import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import MaxKit

/// The pure logic behind a reply's pictures (task 623): sizing in a
/// narrow lane, the thumbnail's pixel bound, the off-main decode,
/// the byte-bounded cache, attachment id checks, the share file's
/// name and the viewer's zoom. Each case was found in the independent
/// review of PR #561.
final class ChatPictureLogicTests: XCTestCase {

    /// Found in the review of PR #561: on a 375 pt iPhone the bubble's
    /// content is about 270 pt wide, and the fixed 280 pt placeholder
    /// stuck out of the bubble, then shrank when the bytes arrived.
    func testThePictureFitsALaneNarrowerThanItsMaximum() {
        var size = chatPictureSize(aspectRatio: 4.0 / 3.0, maxWidth: 280, maxHeight: 340, laneWidth: 270)
        XCTAssertEqual(size.width, 270, accuracy: 0.001)
        XCTAssertEqual(size.height, 202.5, accuracy: 0.001)

        // A portrait picture in a narrow lane: the lane decides.
        size = chatPictureSize(aspectRatio: 0.5, maxWidth: 280, maxHeight: 340, laneWidth: 150)
        XCTAssertEqual(size.width, 150, accuracy: 0.001)
        XCTAssertEqual(size.height, 300, accuracy: 0.001)

        // A wide lane keeps the maximum; no lane is the ideal size.
        size = chatPictureSize(aspectRatio: 4.0 / 3.0, maxWidth: 280, maxHeight: 340, laneWidth: 600)
        XCTAssertEqual(size.width, 280, accuracy: 0.001)
        size = chatPictureSize(aspectRatio: 4.0 / 3.0, maxWidth: 280, maxHeight: 340, laneWidth: nil)
        XCTAssertEqual(size.width, 280, accuracy: 0.001)

        // A zero or negative lane is an empty box, never a negative one.
        size = chatPictureSize(aspectRatio: 1, maxWidth: 280, maxHeight: 340, laneWidth: -10)
        XCTAssertEqual(size.width, 0)
        XCTAssertEqual(size.height, 0)

        // A ratio that is not a number draws square.
        size = chatPictureSize(aspectRatio: .nan, maxWidth: 280, maxHeight: 340, laneWidth: nil)
        XCTAssertEqual(size.width, 280, accuracy: 0.001)
        XCTAssertEqual(size.height, 280, accuracy: 0.001)
    }

    /// Found on the owner's iPhone (2026-12-16, task 791): a portrait
    /// photo they sent filled most of the screen. It now fits a small
    /// square, keeps its shape, and is never stretched past its pixels.
    func testASentPhotoFitsItsSquareWithoutUpscaling() {
        var size = sentPhotoSize(pixelWidth: 3024, pixelHeight: 4032, box: 120)
        XCTAssertEqual(size.width, 90, accuracy: 0.001)
        XCTAssertEqual(size.height, 120, accuracy: 0.001)

        size = sentPhotoSize(pixelWidth: 4032, pixelHeight: 3024, box: 120)
        XCTAssertEqual(size.width, 120, accuracy: 0.001)
        XCTAssertEqual(size.height, 90, accuracy: 0.001)

        size = sentPhotoSize(pixelWidth: 1000, pixelHeight: 1000, box: 160)
        XCTAssertEqual(size.width, 160, accuracy: 0.001)
        XCTAssertEqual(size.height, 160, accuracy: 0.001)

        // A tiny picture keeps its own size.
        size = sentPhotoSize(pixelWidth: 40, pixelHeight: 30, box: 120)
        XCTAssertEqual(size.width, 40, accuracy: 0.001)
        XCTAssertEqual(size.height, 30, accuracy: 0.001)

        // No usable size: the whole square until the bytes say otherwise.
        for (width, height) in [(nil, nil), (0, 50), (50, -1)] as [(Int?, Int?)] {
            size = sentPhotoSize(pixelWidth: width, pixelHeight: height, box: 120)
            XCTAssertEqual(size.width, 120)
            XCTAssertEqual(size.height, 120)
        }
    }

    /// Found in the review of PR #561: a 2048 px picture decoded at
    /// full size to draw a 280 pt thumbnail. The bound is the box the
    /// picture draws in, at the screen's scale.
    func testTheThumbnailIsSizedForTheBubble() {
        // iPhone, 4:3 at 3x: 280 pt wide, 840 px.
        XCTAssertEqual(
            chatPictureThumbnailPixelSize(aspectRatio: 4.0 / 3.0, maxWidth: 280, maxHeight: 340, scale: 3),
            840
        )
        // Portrait: the height bound decides, 340 pt at 3x.
        XCTAssertEqual(
            chatPictureThumbnailPixelSize(aspectRatio: 0.5, maxWidth: 280, maxHeight: 340, scale: 3),
            1020
        )
        // Mac, square at 2x: 360 pt, 720 px.
        XCTAssertEqual(
            chatPictureThumbnailPixelSize(aspectRatio: 1, maxWidth: 360, maxHeight: 420, scale: 2),
            720
        )
        // No size from the engine: the larger bound, so a tall
        // picture is never drawn soft.
        XCTAssertEqual(
            chatPictureThumbnailPixelSize(aspectRatio: nil, maxWidth: 280, maxHeight: 340, scale: 2),
            680
        )
        // A missing scale counts as 1.
        XCTAssertEqual(
            chatPictureThumbnailPixelSize(aspectRatio: 1, maxWidth: 280, maxHeight: 340, scale: 0),
            280
        )
    }

    /// Found in the review of PR #561: the decode had no test. Bytes
    /// that are not a picture decode to nothing, so the view shows its
    /// failed state rather than a blank.
    func testBytesThatAreNotAPictureDecodeToNothing() async {
        XCTAssertNil(decodeChatPicture(Data("not a picture".utf8), maxPixelSize: 840))
        XCTAssertNil(decodeChatPicture(Data(), maxPixelSize: 840))
        let offMain = await downsampleChatPicture(Data("still not".utf8), maxPixelSize: 840)
        XCTAssertNil(offMain)
    }

    func testTheOnePixelPictureDecodes() throws {
        let image = try XCTUnwrap(decodeChatPicture(PictureEngine.png, maxPixelSize: 840))
        XCTAssertEqual(image.width, 1)
        XCTAssertEqual(image.height, 1)
    }

    /// Found in the review of PR #561: the thumbnail's longest side
    /// stays within the bound and the picture keeps its shape.
    func testALargePictureDecodesWithinTheBound() async throws {
        let png = try Self.makePNG(width: 400, height: 200)
        let decoded = await downsampleChatPicture(png, maxPixelSize: 100)
        let image = try XCTUnwrap(decoded)
        XCTAssertLessThanOrEqual(max(image.width, image.height), 100)
        XCTAssertGreaterThan(image.height, 0)
        XCTAssertEqual(Double(image.width) / Double(image.height), 2, accuracy: 0.05)
    }

    /// Found in the review of PR #561: the cache bounded the count,
    /// not the bytes, and a hit did not make a picture recent again.
    func testTheCacheKeepsToItsByteBudgetLeastRecentlyUsedFirst() {
        var cache = ChatPictureCache(byteLimit: 10)
        cache.insert(Data(count: 4), for: "a")
        cache.insert(Data(count: 4), for: "b")
        XCTAssertNotNil(cache.hit("a"))
        cache.insert(Data(count: 4), for: "c")

        // "b" was the least recently used, so it went.
        XCTAssertNil(cache.hit("b"))
        XCTAssertNotNil(cache.hit("a"))
        XCTAssertNotNil(cache.hit("c"))
        XCTAssertEqual(cache.totalBytes, 8)
        XCTAssertEqual(cache.order, ["a", "c"])

        // A picture larger than the whole budget is not kept.
        cache.insert(Data(count: 11), for: "d")
        XCTAssertNil(cache.hit("d"))
        XCTAssertEqual(cache.totalBytes, 8)

        // Storing an id again replaces it; it is never listed twice.
        cache.insert(Data(count: 2), for: "a")
        XCTAssertEqual(cache.order, ["c", "a"])
        XCTAssertEqual(cache.totalBytes, 6)

        cache.removeAll()
        XCTAssertEqual(cache.totalBytes, 0)
        XCTAssertTrue(cache.order.isEmpty)
    }

    /// Found in the review of PR #561: an id from the engine or a
    /// cached transcript went into the request path unchecked.
    func testOnlyPlainAttachmentIdsAreSafe() {
        XCTAssertTrue(isSafeAttachmentID("123e4567-e89b-42d3-a456-426614174000"))
        XCTAssertTrue(isSafeAttachmentID("a1"))
        XCTAssertFalse(isSafeAttachmentID("../conversations/x"))
        XCTAssertFalse(isSafeAttachmentID("a1/../../v1/settings"))
        XCTAssertFalse(isSafeAttachmentID("a1%2F"))
        XCTAssertFalse(isSafeAttachmentID("a1?x=1"))
        XCTAssertFalse(isSafeAttachmentID(""))
        XCTAssertFalse(isSafeAttachmentID(String(repeating: "a", count: 65)))
        XCTAssertFalse(isSafeAttachmentID("ı1"))
    }

    /// Found in the review of PR #561: a hostile id became a picture.
    func testAHostileIdIsNotAPicture() throws {
        let stored = try JSONDecoder().decode(
            MessageOut.self,
            from: Data("""
                {"id":"4e1e9d99f1fe4f4bb4885f195cbccf36","conversation_id":"c1",
                 "role":"assistant","text":"Look.","created_at":"2026-12-15T00:01:00Z",
                 "failure":null,
                 "attachments":[
                   {"id":"../conversations/x","kind":"image","name":"drawing.png",
                    "byte_size":10,"width":8,"height":8},
                   {"id":"a1","kind":"image","name":"drawing.png",
                    "byte_size":10,"width":8,"height":8}]}
                """.utf8)
        )
        XCTAssertEqual(chatPictures(from: stored).map(\.id), ["a1"])
    }

    /// Found at the merge of task 574 into main's task 623: a stored
    /// image was both a picture and an attachment, so its bubble drew
    /// it twice. It is drawn once, as its picture; the video beside it
    /// stays an attachment.
    func testAStoredImageIsDrawnOnceAsItsPicture() throws {
        let stored = try JSONDecoder().decode(
            MessageOut.self,
            from: Data("""
                {"id":"4e1e9d99f1fe4f4bb4885f195cbccf36","conversation_id":"c1",
                 "role":"user","text":"","created_at":"2026-12-15T00:01:00Z",
                 "failure":null,
                 "attachments":[
                   {"id":"a1","kind":"image","name":"photo.png",
                    "byte_size":10,"width":8,"height":8},
                   {"id":"v1","kind":"video","name":"clip.mov",
                    "byte_size":10,"width":null,"height":null}]}
                """.utf8)
        )
        let message = try chatMessage(from: stored)
        XCTAssertEqual(message.pictures.map(\.id), ["a1"])
        XCTAssertEqual(attachmentsBesidePictures(message).map(\.id), ["v1"])
    }

    /// Found in the review of PR #561: every drawn picture shared one
    /// temporary path, and `.` or `..` broke the share.
    func testTheShareFileHasASafeNameInAFolderOfItsOwn() {
        XCTAssertEqual(chatPictureShareName("drawing.png"), "drawing.png")
        XCTAssertEqual(chatPictureShareName("a/b:c.png"), "a-b-c.png")
        XCTAssertEqual(chatPictureShareName("x\u{0}y.png"), "x-y.png")
        XCTAssertEqual(chatPictureShareName(".."), "drawing.png")
        XCTAssertEqual(chatPictureShareName("."), "drawing.png")
        XCTAssertEqual(chatPictureShareName("  "), "drawing.png")
        XCTAssertEqual(chatPictureShareName(""), "drawing.png")

        let temporary = URL(fileURLWithPath: "/tmp/max-test", isDirectory: true)
        XCTAssertEqual(
            chatPictureShareFolder(id: "a1", in: temporary).path,
            "/tmp/max-test/chat-pictures/a1"
        )
        XCTAssertNotEqual(
            chatPictureShareFolder(id: "a1", in: temporary),
            chatPictureShareFolder(id: "a2", in: temporary)
        )
        XCTAssertEqual(
            chatPictureShareFolder(id: "../x", in: temporary).path,
            "/tmp/max-test/chat-pictures/picture"
        )
    }

    func testTheViewerZoomStaysBetweenFitAndFourTimes() {
        XCTAssertEqual(chatPictureScale(afterPinch: 1, magnification: 0.5), 1)
        XCTAssertEqual(chatPictureScale(afterPinch: 2, magnification: 1.5), 3)
        XCTAssertEqual(chatPictureScale(afterPinch: 3, magnification: 3), 4)
        XCTAssertEqual(chatPictureScale(stepping: 1, zoomIn: true), 2)
        XCTAssertEqual(chatPictureScale(stepping: 4, zoomIn: true), 4)
        XCTAssertEqual(chatPictureScale(stepping: 2, zoomIn: false), 1)
        XCTAssertEqual(chatPictureScale(stepping: 1, zoomIn: false), 1)
    }

    /// A solid PNG of the given pixel size, encoded with ImageIO.
    static func makePNG(width: Int, height: Int) throws -> Data {
        let space = try XCTUnwrap(CGColorSpace(name: CGColorSpace.sRGB))
        let context = try XCTUnwrap(
            CGContext(
                data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            )
        )
        context.setFillColor(CGColor(red: 0.2, green: 0.4, blue: 0.8, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        let image = try XCTUnwrap(context.makeImage())
        let output = NSMutableData()
        let destination = try XCTUnwrap(
            CGImageDestinationCreateWithData(output as CFMutableData, UTType.png.identifier as CFString, 1, nil)
        )
        CGImageDestinationAddImage(destination, image, nil)
        XCTAssertTrue(CGImageDestinationFinalize(destination))
        return output as Data
    }
}
