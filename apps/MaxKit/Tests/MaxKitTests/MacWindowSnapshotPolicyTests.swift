#if os(macOS)
import CoreGraphics
import Foundation
import ImageIO
import XCTest
@testable import MaxKit

final class MacWindowSnapshotPolicyTests: XCTestCase {
    private func validate(
        isWindow: Bool = true, count: Int = 1, id: CGWindowID? = 10,
        pid: pid_t? = 42, bundle: String? = "org.example.Fixture", layer: Int? = 0,
        isOnScreen: Bool = true
    ) throws {
        try WindowSnapshotSelection.validate(
            isWindowFilter: isWindow, windowCount: count, id: id, pid: pid,
            bundle: bundle, layer: layer, isOnScreen: isOnScreen, ownBundle: "org.example.MaxFixture"
        )
    }

    func testOnlyOneKnownVisibleWindowMayBeCaptured() throws {
        try validate()
        XCTAssertThrowsError(try validate(isWindow: false))
        XCTAssertThrowsError(try validate(count: 0))
        XCTAssertThrowsError(try validate(count: 2))
        XCTAssertThrowsError(try validate(id: 0))
        XCTAssertThrowsError(try validate(pid: nil))
        XCTAssertThrowsError(try validate(bundle: nil))
        XCTAssertThrowsError(try validate(layer: 2))
        XCTAssertThrowsError(try validate(isOnScreen: false))
    }

    func testMaxAndProtectedWindowsAreRefused() {
        for bundle in ["ORG.EXAMPLE.MAXFIXTURE", "com.apple.passwords", "com.apple.KeychainAccess"] {
            XCTAssertThrowsError(try validate(bundle: bundle)) {
                XCTAssertEqual($0 as? WindowSnapshotError, .protectedWindow)
            }
        }
    }

    @MainActor
    func testAnAlreadyCancelledRequestNeverOpensThePicker() async {
        let task = Task { try await MacWindowSnapshotCapture.shared.capture() }
        task.cancel()
        do {
            _ = try await task.value
            XCTFail("Cancelled capture returned an image")
        } catch {
            XCTAssertEqual(error as? WindowSnapshotError, .cancelled)
        }
    }

    func testSyntheticPixelsEncoderCreatesOneJPEGWithoutSourceMetadata() throws {
        let context = try XCTUnwrap(CGContext(
            data: nil, width: 40, height: 24, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        ))
        context.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: 40, height: 24))
        let image = try XCTUnwrap(context.makeImage())
        let jpeg = try MacWindowSnapshotCapture.encodeJPEG(image)
        XCTAssertEqual(Array(jpeg.prefix(2)), [0xff, 0xd8])
        let source = try XCTUnwrap(CGImageSourceCreateWithData(jpeg as CFData, nil))
        XCTAssertEqual(CGImageSourceGetCount(source), 1)
        let decoded = try XCTUnwrap(CGImageSourceCreateImageAtIndex(source, 0, nil))
        XCTAssertEqual(decoded.width, 40)
        XCTAssertEqual(decoded.height, 24)
        let details = try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(source, 0, nil))
        let properties = details as NSDictionary
        XCTAssertNil(properties[kCGImagePropertyGPSDictionary as String])
        let exif = properties[kCGImagePropertyExifDictionary as String] as? NSDictionary
        XCTAssertNil(exif?[kCGImagePropertyExifUserComment as String])
    }

    func testPixelBoundsAreClampedWithoutGrowingSmallCaptures() throws {
        let large = try WindowSnapshotPixels(points: CGSize(width: 3500, height: 1750), scale: 2)
        XCTAssertEqual(large.width, 1600)
        XCTAssertEqual(large.height, 800)
        let small = try WindowSnapshotPixels(points: CGSize(width: 320, height: 240), scale: 2)
        XCTAssertEqual(small.width, 640)
        XCTAssertEqual(small.height, 480)
        XCTAssertThrowsError(try WindowSnapshotPixels(points: .zero, scale: 2))
        XCTAssertThrowsError(try WindowSnapshotPixels(
            points: CGSize(width: CGFloat.infinity, height: 10), scale: 2
        ))
        XCTAssertThrowsError(try WindowSnapshotPixels(
            points: CGSize(width: 20, height: 10), scale: 0
        ))
    }
}
#endif
