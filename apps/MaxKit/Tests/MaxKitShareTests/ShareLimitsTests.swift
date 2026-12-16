import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import MaxKitShare

/// The sheet's limits and image conversion (task 444): what the
/// sheet refuses before keeping a share, so the drain never meets
/// a file maxd would refuse for good.
final class ShareLimitsTests: XCTestCase {
    func testKindsFollowTheEngineIntake() {
        XCTAssertEqual(ShareFileKind.of(name: "a.heic", contentType: "image/heic"), .image)
        XCTAssertEqual(ShareFileKind.of(name: "a.bin", contentType: "image/png"), .image)
        XCTAssertEqual(ShareFileKind.of(name: "a.pdf", contentType: "application/pdf"), .pdf)
        XCTAssertEqual(ShareFileKind.of(name: "a.md", contentType: "text/markdown"), .text)
        XCTAssertEqual(ShareFileKind.of(name: "a.mov", contentType: "video/quicktime"), .video)
        XCTAssertEqual(ShareFileKind.of(name: "a.mp4", contentType: "video/mp4"), .video)
        XCTAssertNil(ShareFileKind.of(name: "a.avi", contentType: "video/x-msvideo"))
        XCTAssertNil(ShareFileKind.of(name: "a.zip", contentType: "application/zip"))
    }

    func testAdmissionCapsCountKindAndTotal() {
        var admission = ShareAdmission()
        XCTAssertEqual(admission.admit(kind: nil, bytes: 1), .unsupported)
        XCTAssertEqual(admission.admit(kind: .image, bytes: 6 * 1024 * 1024), .tooLarge)
        for _ in 0..<4 {
            XCTAssertNil(admission.admit(kind: .pdf, bytes: 4 * 1024 * 1024))
        }
        // The fifth file would pass the total; a sixth never does.
        XCTAssertNil(admission.admit(kind: .text, bytes: 1024))
        XCTAssertEqual(admission.admit(kind: .text, bytes: 1), .tooManyFiles)

        var total = ShareAdmission()
        XCTAssertNil(total.admit(kind: .pdf, bytes: 15 * 1024 * 1024))
        XCTAssertEqual(total.admit(kind: .pdf, bytes: 6 * 1024 * 1024), .tooLarge)
        XCTAssertEqual(total.fileCount, 1)
    }

    func testVideoCountsTowardTheFileAndByteTotals() {
        var admission = ShareAdmission()
        // A video at the sheet's whole total goes; nothing else does.
        XCTAssertNil(admission.admit(kind: .video, bytes: 20 * 1024 * 1024))
        XCTAssertEqual(admission.admit(kind: .text, bytes: 1), .tooLarge)
        XCTAssertEqual(admission.fileCount, 1)
        // Over the total is refused however large the engine's own
        // video cap is.
        var over = ShareAdmission()
        XCTAssertEqual(over.admit(kind: .video, bytes: 21 * 1024 * 1024), .tooLarge)
        XCTAssertEqual(over.fileCount, 0)
    }

    func testOversizedPictureConvertsToJPEGWithinTheEdge() throws {
        let image = try normalizedShareImage(png(width: 3000, height: 100))
        XCTAssertTrue(image.isJPEG)
        XCTAssertEqual(Array(image.data.prefix(2)), [0xFF, 0xD8])
        let source = try XCTUnwrap(
            CGImageSourceCreateWithData(image.data as CFData, nil)
        )
        let properties = try XCTUnwrap(
            CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any]
        )
        XCTAssertEqual(properties[kCGImagePropertyPixelWidth] as? Int, 2048)
        XCTAssertEqual(shareImageName("photo.heic", isJPEG: true), "photo.jpg")
    }

    func testSmallCleanPNGPassesThroughAndGarbageThrows() throws {
        let data = png(width: 10, height: 10)
        let image = try normalizedShareImage(data)
        XCTAssertFalse(image.isJPEG)
        XCTAssertEqual(image.data, data)
        XCTAssertThrowsError(try normalizedShareImage(Data("not an image".utf8)))
    }

    private func png(width: Int, height: Int) -> Data {
        let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        )!
        let data = NSMutableData()
        let destination = CGImageDestinationCreateWithData(
            data, UTType.png.identifier as CFString, 1, nil
        )!
        CGImageDestinationAddImage(destination, context.makeImage()!, nil)
        CGImageDestinationFinalize(destination)
        return data as Data
    }
}
