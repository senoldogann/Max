import Foundation
import XCTest

@testable import MaxKitCore

final class SentPhotoTests: XCTestCase {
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

    /// Task 791: a panoramic image must not be cropped, and a narrow
    /// bubble can only shrink it further.
    func testPanoramasAndNarrowBubblesKeepTheWholePhoto() {
        let photo = sentPhotoSize(pixelWidth: 1400, pixelHeight: 140, box: 120)
        XCTAssertEqual(photo.width, 120, accuracy: 0.001)
        XCTAssertEqual(photo.height, 12, accuracy: 0.001)
        let narrow = chatPictureSize(
            aspectRatio: 10, maxWidth: photo.width, maxHeight: photo.height, laneWidth: 80
        )
        XCTAssertEqual(narrow.width, 80, accuracy: 0.001)
        XCTAssertEqual(narrow.height, 8, accuracy: 0.001)
    }

    /// Task 791: floating-point overshoot must not wrap a pair of
    /// photos whose combined width exactly fits the row.
    func testFittedWidthNeverSpillsPastTheSide() {
        for (pixels, side) in [(157, 120.0), (281, 160.0)] {
            let size = sentPhotoSize(pixelWidth: pixels, pixelHeight: 100, box: side)
            XCTAssertEqual(size.width, side)
        }
    }

    /// Task 791: adjacent photos fit exactly at the boundary, then
    /// wrap below the tallest preceding photo, not just its neighbour.
    /// Task 903: the wrapped row right-aligns with the widest row.
    func testRowsWrapInOrderAtTheBubbleEdge() {
        let photos = [
            CGSize(width: 90, height: 120), CGSize(width: 120, height: 90),
            CGSize(width: 120, height: 120), CGSize(width: 44, height: 44),
        ]
        let frames = sentPhotoFrames(sizes: photos, limit: 216, spacing: 6)
        XCTAssertEqual(frames.map(\.size), photos)
        XCTAssertEqual(frames.map(\.origin), [
            CGPoint(x: 0, y: 0), CGPoint(x: 96, y: 0), CGPoint(x: 46, y: 126), CGPoint(x: 172, y: 126),
        ])
        // At 215 pt the rows are 90, 120 and 120 + 6 + 44 = 170 wide, so
        // the second row right-aligns 50 pt in, under the widest row.
        let narrow = sentPhotoFrames(sizes: photos, limit: 215, spacing: 6)
        XCTAssertEqual(narrow[1].origin, CGPoint(x: 50, y: 126))
        XCTAssertTrue(sentPhotoFrames(sizes: [], limit: 216, spacing: 6).isEmpty)
    }

    /// Found reviewing PR #869: a 234.57 pt row snapped to 234.5 pt
    /// at 2x and added a row only during placement, outside its height.
    func testFractionalRowsMeasureAndFitOnTheSamePixelGrid() {
        for (scale, first, outward, inward) in [
            (2.0, 108.57, 235.0, 234.5), (3.0, 108.49, 704.0 / 3, 703.0 / 3),
        ] as [(CGFloat, CGFloat, CGFloat, CGFloat)] {
            let photos = [CGSize(width: first, height: 120), CGSize(width: 120, height: 90)]
            let roomy = sentPhotoFrames(sizes: photos, limit: 260, spacing: 6)
            let width = roomy[1].origin.x + roomy[1].size.width
            let snappedWidth = sentPhotoPixelWidth(width, scale: scale, rule: .up)
            XCTAssertEqual(snappedWidth, outward, accuracy: 0.0001)
            XCTAssertGreaterThanOrEqual(snappedWidth, width)
            XCTAssertEqual(sentPhotoFrames(sizes: photos, limit: snappedWidth, spacing: 6), roomy)

            let tightWidth = sentPhotoPixelWidth(width, scale: scale, rule: .down)
            XCTAssertEqual(tightWidth, inward, accuracy: 0.0001)
            XCTAssertLessThanOrEqual(tightWidth, width)
            let tight = sentPhotoFrames(sizes: photos, limit: tightWidth, spacing: 6)
            XCTAssertEqual(tight.map(\.size), photos)
            XCTAssertEqual(tight[1].origin, CGPoint(x: 0, y: 126))
        }
    }
}
