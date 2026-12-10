import Foundation
import XCTest
@testable import MaxKit

/// The frame decoder against bytes produced by the Python encoder.
/// Fixtures come from `engine/src/maxd/live/frames.py` `encode_frame`,
/// generated with a one-off script and pasted here as hex.
final class LiveFrameTests: XCTestCase {

    // Browser JPEG frame: sequence 7, captured at 1795000000000 ms,
    // 1280x800, payload is a minimal JPEG.
    private static let browserJPEG = Data(hex:
        "4d0101000000000000000007000001a1ee565e00000005000000032000000016"
        + "ffd8ffe000104a46494600010101006000600000ffd9")

    // Desktop H.264 key frame: sequence 42, captured at 1795000001234 ms,
    // 1920x1080, payload is a minimal access unit.
    private static let desktopH264Key = Data(hex:
        "4d020200000000000000002a000001a1ee5662d2000007800000043800000007"
        + "00000001676400")

    // Browser JPEG frame with an empty payload: sequence 0, 1x1.
    private static let emptyPayload = Data(hex:
        "4d01010000000000000000000000000000000000000000010000000100000000")

    func testBrowserJPEGFrame() throws {
        let frame = try decodeLiveFrame(Self.browserJPEG)
        XCTAssertEqual(frame.stream, .browser)
        XCTAssertEqual(frame.frameType, .jpeg)
        XCTAssertEqual(frame.sequence, 7)
        XCTAssertEqual(frame.captureTimestampMs, 1_795_000_000_000)
        XCTAssertEqual(frame.width, 1280)
        XCTAssertEqual(frame.height, 800)
        XCTAssertEqual(frame.payload.count, 22)
        XCTAssertEqual(frame.payload.prefix(6), Data([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10]))
        XCTAssertEqual(
            frame.captureDate.timeIntervalSince1970,
            1_795_000_000,
            accuracy: 0.001
        )
    }

    func testDesktopH264KeyFrame() throws {
        let frame = try decodeLiveFrame(Self.desktopH264Key)
        XCTAssertEqual(frame.stream, .desktop)
        XCTAssertEqual(frame.frameType, .h264Key)
        XCTAssertEqual(frame.sequence, 42)
        XCTAssertEqual(frame.captureTimestampMs, 1_795_000_001_234)
        XCTAssertEqual(frame.width, 1920)
        XCTAssertEqual(frame.height, 1080)
        XCTAssertEqual(frame.payload, Data([0x00, 0x00, 0x00, 0x01, 0x67, 0x64, 0x00]))
    }

    func testEmptyPayloadFrame() throws {
        let frame = try decodeLiveFrame(Self.emptyPayload)
        XCTAssertEqual(frame.sequence, 0)
        XCTAssertTrue(frame.payload.isEmpty)
    }

    func testShortData() {
        // Only 10 bytes: shorter than the 32-byte header.
        let data = Data(Self.browserJPEG.prefix(10))
        XCTAssertThrowsError(try decodeLiveFrame(data)) { error in
            XCTAssertEqual(error as? LiveFrameError, .tooShort(actual: 10))
        }
    }

    func testBadMagic() {
        // First byte 0x4E instead of 0x4D.
        let data = Data(hex:
            "4e0101000000000000000007000001a1ee565e00000005000000032000000016"
            + "ffd8ffe000104a46494600010101006000600000ffd9")
        XCTAssertThrowsError(try decodeLiveFrame(data)) { error in
            XCTAssertEqual(error as? LiveFrameError, .badMagic(0x4E))
        }
    }

    func testReservedByte() {
        // Reserved byte (offset 3) set to 1.
        let data = Data(hex:
            "4d0101010000000000000007000001a1ee565e00000005000000032000000016"
            + "ffd8ffe000104a46494600010101006000600000ffd9")
        XCTAssertThrowsError(try decodeLiveFrame(data)) { error in
            XCTAssertEqual(error as? LiveFrameError, .reservedByte(1))
        }
    }

    func testUnknownStreamKind() {
        // Stream kind (offset 1) set to 9.
        let data = Data(hex:
            "4d0901000000000000000007000001a1ee565e00000005000000032000000016"
            + "ffd8ffe000104a46494600010101006000600000ffd9")
        XCTAssertThrowsError(try decodeLiveFrame(data)) { error in
            XCTAssertEqual(error as? LiveFrameError, .unknownStreamKind(9))
        }
    }

    func testUnknownFrameType() {
        // Frame type (offset 2) set to 7.
        let data = Data(hex:
            "4d0107000000000000000007000001a1ee565e00000005000000032000000016"
            + "ffd8ffe000104a46494600010101006000600000ffd9")
        XCTAssertThrowsError(try decodeLiveFrame(data)) { error in
            XCTAssertEqual(error as? LiveFrameError, .unknownFrameType(7))
        }
    }

    func testPayloadLengthMismatch() {
        // Header says 22 payload bytes, only 17 follow.
        let data = Data(Self.browserJPEG.dropLast(5))
        XCTAssertThrowsError(try decodeLiveFrame(data)) { error in
            XCTAssertEqual(
                error as? LiveFrameError,
                .payloadLengthMismatch(expected: 22, actual: 17)
            )
        }
    }

    func testFrameAgeText() {
        let capture = Date(timeIntervalSince1970: 1_795_000_000)
        XCTAssertEqual(
            liveFrameAgeText(captureDate: capture, now: capture, locale: Locale(identifier: "en_US")),
            "just now"
        )
        XCTAssertEqual(
            liveFrameAgeText(captureDate: capture, now: capture.addingTimeInterval(3), locale: Locale(identifier: "en_US")),
            "3s ago"
        )
        XCTAssertEqual(
            liveFrameAgeText(captureDate: capture, now: capture.addingTimeInterval(-5), locale: Locale(identifier: "en_US")),
            "just now"
        )
    }
}

extension Data {
    /// Hex bytes, ignoring whitespace. Test-only helper.
    fileprivate init(hex: String) {
        let digits = hex.filter { !$0.isWhitespace }
        var bytes = [UInt8]()
        bytes.reserveCapacity(digits.count / 2)
        var index = digits.startIndex
        while index < digits.endIndex {
            let next = digits.index(index, offsetBy: 2)
            bytes.append(UInt8(digits[index..<next], radix: 16) ?? 0)
            index = next
        }
        self.init(bytes)
    }
}
