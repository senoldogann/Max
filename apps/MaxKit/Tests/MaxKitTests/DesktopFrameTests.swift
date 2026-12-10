import CoreMedia
import Foundation
import XCTest
@testable import MaxKit

/// Desktop frame parsing, sample-buffer building, control messages, and
/// the playback recovery rules.
///
/// The recorded frames in `Resources/` are real H.264: dot's #102 branch
/// (`feat/desktop-live`) carries no recorded bench fixtures, only the live
/// bench in `engine/bench/live_desktop.py`, so these were encoded with
/// ffmpeg (`testsrc2`, 320x200, libx264 high profile, no B-frames) and
/// wrapped in the engine's wire format: the 32-byte header, then for the
/// key frame the u16 avcC length, avcC, and access unit, and for the
/// delta the access unit alone.
final class DesktopFrameTests: XCTestCase {

    private func recordedFrame(_ recorded: String) throws -> LiveFrame {
        let hex = recorded.filter { !$0.isWhitespace }
        var bytes = [UInt8]()
        bytes.reserveCapacity(hex.count / 2)
        var index = hex.startIndex
        while index < hex.endIndex {
            let next = hex.index(index, offsetBy: 2)
            bytes.append(try XCTUnwrap(UInt8(hex[index..<next], radix: 16)))
            index = next
        }
        return try decodeLiveFrame(Data(bytes))
    }

    private func frame(
        stream: LiveStreamKind, type: LiveFrameType, sequence: UInt64, payload: Data
    ) -> LiveFrame {
        LiveFrame(
            stream: stream, frameType: type, sequence: sequence,
            captureTimestampMs: 1_795_000_000_000, width: 320, height: 200,
            payload: payload
        )
    }

    // MARK: - Recorded frames

    func testRecordedKeyFrame() throws {
        let desktop = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.keyFrameHex))
        XCTAssertTrue(desktop.isKeyFrame)
        XCTAssertEqual(desktop.sequence, 1)
        XCTAssertEqual(desktop.width, 320)
        XCTAssertEqual(desktop.height, 200)
        let configuration = try XCTUnwrap(desktop.configuration)
        XCTAssertEqual(configuration.first, 1)
        XCTAssertFalse(desktop.accessUnit.isEmpty)
    }

    func testRecordedDeltaFrame() throws {
        let desktop = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.deltaFrameHex))
        XCTAssertFalse(desktop.isKeyFrame)
        XCTAssertNil(desktop.configuration)
        XCTAssertEqual(desktop.sequence, 2)
        XCTAssertFalse(desktop.accessUnit.isEmpty)
    }

    func testRecordedFramesBuildSampleBuffers() throws {
        let key = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.keyFrameHex))
        let delta = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.deltaFrameHex))
        let description = try makeDesktopFormatDescription(
            configuration: XCTUnwrap(key.configuration),
            width: key.width, height: key.height
        )
        XCTAssertEqual(
            CMFormatDescriptionGetMediaSubType(description), kCMVideoCodecType_H264
        )
        let dimensions = CMVideoFormatDescriptionGetDimensions(description)
        XCTAssertEqual(dimensions.width, 320)
        XCTAssertEqual(dimensions.height, 200)
        for desktop in [key, delta] {
            let sampleBuffer = try makeDesktopSampleBuffer(
                frame: desktop, formatDescription: description
            )
            XCTAssertEqual(CMSampleBufferGetNumSamples(sampleBuffer), 1)
            XCTAssertEqual(
                CMSampleBufferGetTotalSampleSize(sampleBuffer),
                desktop.accessUnit.count
            )
            XCTAssertEqual(
                CMSampleBufferGetPresentationTimeStamp(sampleBuffer),
                CMTime(value: CMTimeValue(desktop.captureTimestampMs), timescale: 1000)
            )
        }
    }

    // MARK: - Malformed input

    func testBrowserFrameIsNotDesktop() {
        let jpeg = frame(stream: .browser, type: .jpeg, sequence: 1, payload: Data([0xFF, 0xD8]))
        XCTAssertThrowsError(try DesktopFrame(frame: jpeg)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .notDesktop)
        }
    }

    func testDesktopJPEGIsUnsupported() {
        let jpeg = frame(stream: .desktop, type: .jpeg, sequence: 1, payload: Data([0xFF, 0xD8]))
        XCTAssertThrowsError(try DesktopFrame(frame: jpeg)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .unsupportedType(.jpeg))
        }
    }

    func testKeyFrameWithoutConfigurationLength() {
        let key = frame(stream: .desktop, type: .h264Key, sequence: 1, payload: Data([0x00]))
        XCTAssertThrowsError(try DesktopFrame(frame: key)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .missingConfigurationLength)
        }
    }

    func testKeyFrameWithEmptyConfiguration() {
        let payload = Data([0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x65])
        let key = frame(stream: .desktop, type: .h264Key, sequence: 1, payload: payload)
        XCTAssertThrowsError(try DesktopFrame(frame: key)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .emptyConfiguration)
        }
    }

    func testKeyFrameConfigurationOverrunsPayload() {
        // Declares a 16-byte avcC, carries 2 bytes after the length.
        let payload = Data([0x00, 0x10, 0x01, 0x64])
        let key = frame(stream: .desktop, type: .h264Key, sequence: 1, payload: payload)
        XCTAssertThrowsError(try DesktopFrame(frame: key)) { error in
            XCTAssertEqual(
                error as? DesktopFrameError,
                .configurationOverrunsPayload(declared: 16, available: 2)
            )
        }
    }

    func testKeyFrameWithInvalidConfiguration() throws {
        // A real access unit behind a configuration that is not avcC v1
        // with a 4-byte NAL length field.
        let recorded = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.keyFrameHex))
        var payload = Data([0x00, 0x07, 0x02, 0x64, 0x00, 0x1F, 0xFF, 0xE1, 0x00])
        payload.append(recorded.accessUnit)
        let key = frame(stream: .desktop, type: .h264Key, sequence: 1, payload: payload)
        XCTAssertThrowsError(try DesktopFrame(frame: key)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .invalidConfiguration)
        }
    }

    func testDeltaWithTruncatedAccessUnit() {
        // The NAL length says 9 bytes; only 2 follow.
        let payload = Data([0x00, 0x00, 0x00, 0x09, 0x41, 0x01])
        let delta = frame(stream: .desktop, type: .h264Delta, sequence: 1, payload: payload)
        XCTAssertThrowsError(try DesktopFrame(frame: delta)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .invalidAccessUnit)
        }
    }

    func testDeltaWithEmptyAccessUnit() {
        let delta = frame(stream: .desktop, type: .h264Delta, sequence: 1, payload: Data())
        XCTAssertThrowsError(try DesktopFrame(frame: delta)) { error in
            XCTAssertEqual(error as? DesktopFrameError, .emptyAccessUnit)
        }
    }

    // MARK: - Control messages

    func testControlMessageEncoding() throws {
        XCTAssertEqual(
            try LiveControlMessage.watchDesktop(maxWidth: 1280, maxHeight: 800).encoded(),
            #"{"max_height":800,"max_width":1280,"watch":"desktop"}"#
        )
        XCTAssertEqual(
            try LiveControlMessage.watchBrowser(maxWidth: 1280, maxHeight: 800).encoded(),
            #"{"max_height":800,"max_width":1280,"watch":"browser"}"#
        )
        XCTAssertEqual(
            try LiveControlMessage.requestKeyFrame.encoded(),
            #"{"request_key_frame":true}"#
        )
        XCTAssertEqual(try LiveControlMessage.stop.encoded(), #"{"stop":true}"#)
        XCTAssertEqual(
            try LiveControlMessage.desktopAck(sequence: 42).encoded(),
            #"{"desktop_ack":42}"#
        )
    }

    // MARK: - Playback recovery

    func testDeltaBeforeKeyFrameIsDropped() throws {
        var state = DesktopPlaybackState()
        let delta = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.deltaFrameHex))
        XCTAssertEqual(state.receive(delta), .dropAndRequestKeyFrame)
        XCTAssertFalse(state.isPlaying)
    }

    func testKeyThenDeltaPlaysAndGapFlushes() throws {
        var state = DesktopPlaybackState()
        let key = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.keyFrameHex))
        let delta = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.deltaFrameHex))
        XCTAssertEqual(state.receive(key), .enqueue)
        XCTAssertTrue(state.isPlaying)
        XCTAssertEqual(state.receive(delta), .enqueue)
        // Sequence 4 after 2: frame 3 never arrived, decoding cannot go on.
        let gap = frame(
            stream: .desktop, type: .h264Delta, sequence: 4, payload: delta.accessUnit
        )
        XCTAssertEqual(
            state.receive(try DesktopFrame(frame: gap)),
            .flushDropAndRequestKeyFrame
        )
        XCTAssertFalse(state.isPlaying)
        // And a delta after the flush waits for the next key frame.
        XCTAssertEqual(state.receive(delta), .dropAndRequestKeyFrame)
        XCTAssertEqual(state.receive(key), .enqueue)
    }

    func testSequenceJumpToKeyFrameResumes() throws {
        // The host drops frames under flow control and resumes with a key
        // frame whose sequence jumps past the deltas that never arrived:
        // that is normal playback, not an error.
        var state = DesktopPlaybackState()
        let key = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.keyFrameHex))
        let delta = try DesktopFrame(frame: recordedFrame(DesktopFrameFixtures.deltaFrameHex))
        XCTAssertEqual(state.receive(key), .enqueue)
        XCTAssertEqual(state.receive(delta), .enqueue)
        let configuration = try XCTUnwrap(key.configuration)
        var payload = Data([
            UInt8(configuration.count >> 8), UInt8(configuration.count & 0xff),
        ])
        payload.append(configuration)
        payload.append(key.accessUnit)
        let resumed = frame(
            stream: .desktop, type: .h264Key, sequence: 9, payload: payload
        )
        XCTAssertEqual(state.receive(try DesktopFrame(frame: resumed)), .enqueue)
        XCTAssertTrue(state.isPlaying)
        XCTAssertEqual(state.lastSequence, 9)
    }
}
