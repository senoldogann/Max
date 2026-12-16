import CoreMedia
import Foundation

/// Why a live frame is not a playable desktop frame.
public enum DesktopFrameError: Error, Equatable {
    case notDesktop
    case unsupportedType(LiveFrameType)
    case missingConfigurationLength
    case emptyConfiguration
    case configurationOverrunsPayload(declared: Int, available: Int)
    case emptyAccessUnit
    case invalidAccessUnit
    case invalidConfiguration
    case formatDescriptionFailed(OSStatus)
    case sampleBufferFailed(OSStatus)
}

extension DesktopFrameError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .notDesktop:
            return String(localized: "the frame is not from the desktop stream", table: "Live", bundle: .module)
        case .unsupportedType:
            return String(localized: "the desktop frame is not H.264", table: "Live", bundle: .module)
        case .missingConfigurationLength, .emptyConfiguration,
            .configurationOverrunsPayload, .invalidConfiguration:
            return String(localized: "the desktop key frame has no usable decoder configuration", table: "Live", bundle: .module)
        case .emptyAccessUnit, .invalidAccessUnit:
            return String(localized: "the desktop frame has no usable picture data", table: "Live", bundle: .module)
        case .formatDescriptionFailed(let status), .sampleBufferFailed(let status):
            return String(localized: "the desktop frame could not be prepared for playback (\(Int(status)))", table: "Live", bundle: .module)
        }
    }
}

/// One desktop picture from the live WebSocket, split into the pieces
/// playback needs. The wire is fixed by the engine (`desktop_frames.py`):
/// a key frame's payload is a big-endian u16 avcC length, the avcC record
/// (SPS/PPS, 4-byte NAL length field), then one AVCC access unit; a delta
/// frame's payload is the access unit alone.
public struct DesktopFrame: Sendable, Equatable {
    public let sequence: UInt64
    public let captureTimestampMs: UInt64
    public let width: Int
    public let height: Int
    /// The avcC decoder configuration record; present on key frames only.
    public let configuration: Data?
    /// One AVCC access unit: length-prefixed NAL units.
    public let accessUnit: Data

    public var isKeyFrame: Bool { configuration != nil }

    /// When the frame was captured, from its millisecond Unix timestamp.
    public var captureDate: Date {
        Date(timeIntervalSince1970: TimeInterval(captureTimestampMs) / 1000)
    }

    public init(frame: LiveFrame) throws {
        guard frame.stream == .desktop else { throw DesktopFrameError.notDesktop }
        switch frame.frameType {
        case .h264Key:
            let (configuration, accessUnit) = try Self.splitKeyPayload(frame.payload)
            try Self.validateConfiguration(configuration)
            try Self.validateAccessUnit(accessUnit)
            self.configuration = configuration
            self.accessUnit = accessUnit
        case .h264Delta:
            try Self.validateAccessUnit(frame.payload)
            self.configuration = nil
            self.accessUnit = frame.payload
        case .jpeg:
            throw DesktopFrameError.unsupportedType(frame.frameType)
        }
        self.sequence = frame.sequence
        self.captureTimestampMs = frame.captureTimestampMs
        self.width = frame.width
        self.height = frame.height
    }

    /// Splits a key payload into its avcC record and access unit.
    private static func splitKeyPayload(_ payload: Data) throws -> (Data, Data) {
        guard payload.count >= 2 else {
            throw DesktopFrameError.missingConfigurationLength
        }
        let declared = Int(payload[payload.startIndex]) << 8
            | Int(payload[payload.startIndex + 1])
        guard declared > 0 else { throw DesktopFrameError.emptyConfiguration }
        let available = payload.count - 2
        guard declared < available else {
            throw DesktopFrameError.configurationOverrunsPayload(
                declared: declared, available: available
            )
        }
        let configuration = payload.dropFirst(2).prefix(declared)
        let accessUnit = payload.dropFirst(2 + declared)
        return (Data(configuration), Data(accessUnit))
    }

    /// The avcC record must be version 1 with a 4-byte NAL length field and
    /// at least one SPS and one PPS, or no decoder can start from it.
    private static func validateConfiguration(_ configuration: Data) throws {
        let bytes = [UInt8](configuration)
        // Fixed header: version, profile, compatibility, level,
        // lengthSizeMinusOne, then the SPS count.
        guard bytes.count >= 7, bytes[0] == 1, bytes[4] & 0x03 == 0x03 else {
            throw DesktopFrameError.invalidConfiguration
        }
        var offset = 5
        let spsCount = Int(bytes[offset] & 0x1F)
        offset += 1
        guard spsCount >= 1 else { throw DesktopFrameError.invalidConfiguration }
        for _ in 0..<spsCount {
            offset = try skipParameterSet(bytes, at: offset)
        }
        guard offset < bytes.count else { throw DesktopFrameError.invalidConfiguration }
        let ppsCount = Int(bytes[offset])
        offset += 1
        guard ppsCount >= 1 else { throw DesktopFrameError.invalidConfiguration }
        for _ in 0..<ppsCount {
            offset = try skipParameterSet(bytes, at: offset)
        }
        // Trailing bytes are the profile extension fields (chroma format,
        // bit depths, SPS extension); they are allowed, not required.
    }

    /// Returns the offset just past one length-prefixed parameter set.
    private static func skipParameterSet(_ bytes: [UInt8], at offset: Int) throws -> Int {
        guard offset + 2 <= bytes.count else {
            throw DesktopFrameError.invalidConfiguration
        }
        let length = Int(bytes[offset]) << 8 | Int(bytes[offset + 1])
        let end = offset + 2 + length
        guard length > 0, end <= bytes.count else {
            throw DesktopFrameError.invalidConfiguration
        }
        return end
    }

    /// Every NAL unit must be length-prefixed and exactly fill the unit.
    private static func validateAccessUnit(_ accessUnit: Data) throws {
        guard !accessUnit.isEmpty else { throw DesktopFrameError.emptyAccessUnit }
        var offset = accessUnit.startIndex
        while offset < accessUnit.endIndex {
            guard accessUnit.endIndex - offset >= 5 else {
                throw DesktopFrameError.invalidAccessUnit
            }
            let length = accessUnit[offset..<offset + 4].reduce(0) {
                ($0 << 8) | Int($1)
            }
            guard length > 0, offset + 4 + length <= accessUnit.endIndex else {
                throw DesktopFrameError.invalidAccessUnit
            }
            offset += 4 + length
        }
    }
}

/// Builds the `CMVideoFormatDescription` a key frame's avcC describes, so
/// the display layer can decode this and the deltas that follow it.
public func makeDesktopFormatDescription(
    configuration: Data,
    width: Int,
    height: Int
) throws -> CMVideoFormatDescription {
    let atoms: [String: Any] = ["avcC": configuration]
    let extensions: [String: Any] = [
        kCMFormatDescriptionExtension_SampleDescriptionExtensionAtoms as String: atoms
    ]
    var description: CMVideoFormatDescription?
    let status = CMVideoFormatDescriptionCreate(
        allocator: kCFAllocatorDefault,
        codecType: kCMVideoCodecType_H264,
        width: Int32(width),
        height: Int32(height),
        extensions: extensions as CFDictionary,
        formatDescriptionOut: &description
    )
    guard status == noErr, let description else {
        throw DesktopFrameError.formatDescriptionFailed(status)
    }
    return description
}

/// Wraps one access unit in a `CMSampleBuffer` timed at its capture time,
/// marked to display as soon as the layer can: this is a live view, so a
/// late frame is worth less than the next one.
public func makeDesktopSampleBuffer(
    frame: DesktopFrame,
    formatDescription: CMVideoFormatDescription
) throws -> CMSampleBuffer {
    var blockBuffer: CMBlockBuffer?
    var status = CMBlockBufferCreateWithMemoryBlock(
        allocator: kCFAllocatorDefault,
        memoryBlock: nil,
        blockLength: frame.accessUnit.count,
        blockAllocator: kCFAllocatorDefault,
        customBlockSource: nil,
        offsetToData: 0,
        dataLength: frame.accessUnit.count,
        flags: 0,
        blockBufferOut: &blockBuffer
    )
    guard status == noErr, let blockBuffer else {
        throw DesktopFrameError.sampleBufferFailed(status)
    }
    status = frame.accessUnit.withUnsafeBytes { bytes in
        guard let base = bytes.baseAddress else { return OSStatus(-1) }
        return CMBlockBufferReplaceDataBytes(
            with: base,
            blockBuffer: blockBuffer,
            offsetIntoDestination: 0,
            dataLength: frame.accessUnit.count
        )
    }
    guard status == noErr else {
        throw DesktopFrameError.sampleBufferFailed(status)
    }
    var timing = CMSampleTimingInfo(
        duration: .invalid,
        presentationTimeStamp: CMTime(
            value: CMTimeValue(frame.captureTimestampMs), timescale: 1000
        ),
        decodeTimeStamp: .invalid
    )
    var sampleSize = frame.accessUnit.count
    var sampleBuffer: CMSampleBuffer?
    status = CMSampleBufferCreate(
        allocator: kCFAllocatorDefault,
        dataBuffer: blockBuffer,
        dataReady: true,
        makeDataReadyCallback: nil,
        refcon: nil,
        formatDescription: formatDescription,
        sampleCount: 1,
        sampleTimingEntryCount: 1,
        sampleTimingArray: &timing,
        sampleSizeEntryCount: 1,
        sampleSizeArray: &sampleSize,
        sampleBufferOut: &sampleBuffer
    )
    guard status == noErr, let sampleBuffer else {
        throw DesktopFrameError.sampleBufferFailed(status)
    }
    if let attachments = CMSampleBufferGetSampleAttachmentsArray(
        sampleBuffer, createIfNecessary: true
    ) as? [NSMutableDictionary], let first = attachments.first {
        first[kCMSampleAttachmentKey_DisplayImmediately as String] = true
        if !frame.isKeyFrame {
            first[kCMSampleAttachmentKey_NotSync as String] = true
        }
    }
    return sampleBuffer
}
