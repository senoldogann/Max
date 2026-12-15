import Foundation

/// Which live stream a frame belongs to. Mirrors `StreamKind` in
/// `engine/src/maxd/live/frames.py`.
public enum LiveStreamKind: UInt8, Sendable, Equatable {
    case browser = 1
    case desktop = 2
}

/// How a frame payload is encoded. Mirrors `FrameType` in
/// `engine/src/maxd/live/frames.py`.
public enum LiveFrameType: UInt8, Sendable, Equatable {
    case jpeg = 1
    case h264Key = 2
    case h264Delta = 3
}

/// One live-view frame: the header fields plus the encoded payload.
public struct LiveFrame: Sendable, Equatable {
    public let stream: LiveStreamKind
    public let frameType: LiveFrameType
    public let sequence: UInt64
    public let captureTimestampMs: UInt64
    public let width: Int
    public let height: Int
    public let payload: Data

    public init(
        stream: LiveStreamKind,
        frameType: LiveFrameType,
        sequence: UInt64,
        captureTimestampMs: UInt64,
        width: Int,
        height: Int,
        payload: Data
    ) {
        self.stream = stream
        self.frameType = frameType
        self.sequence = sequence
        self.captureTimestampMs = captureTimestampMs
        self.width = width
        self.height = height
        self.payload = payload
    }

    /// When the frame was captured, from its millisecond Unix timestamp.
    public var captureDate: Date {
        Date(timeIntervalSince1970: TimeInterval(captureTimestampMs) / 1000)
    }
}

/// Why a binary live-view message is not a frame.
public enum LiveFrameError: Error, Equatable {
    case tooShort(actual: Int)
    case badMagic(UInt8)
    case reservedByte(UInt8)
    case unknownStreamKind(UInt8)
    case unknownFrameType(UInt8)
    case invalidWidth(Int)
    case invalidHeight(Int)
    case payloadLengthMismatch(expected: Int, actual: Int)
}

extension LiveFrameError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .tooShort(let actual):
            return String(localized: "frame is \(actual) bytes, shorter than the \(LiveFrame.headerSize)-byte header", table: "Live", bundle: .module)
        case .badMagic(let magic):
            return String(localized: "bad magic/version byte \(Int(magic)), expected \(Int(LiveFrame.magicVersion))", table: "Live", bundle: .module)
        case .reservedByte(let value):
            return String(localized: "reserved byte must be 0, got \(Int(value))", table: "Live", bundle: .module)
        case .unknownStreamKind(let kind):
            return String(localized: "unknown stream kind \(Int(kind))", table: "Live", bundle: .module)
        case .unknownFrameType(let type):
            return String(localized: "unknown frame type \(Int(type))", table: "Live", bundle: .module)
        case .invalidWidth(let width):
            return String(localized: "width must be at least 1, got \(width)", table: "Live", bundle: .module)
        case .invalidHeight(let height):
            return String(localized: "height must be at least 1, got \(height)", table: "Live", bundle: .module)
        case .payloadLengthMismatch(let expected, let actual):
            return String(localized: "payload is \(actual) bytes, header says \(expected)", table: "Live", bundle: .module)
        }
    }
}

extension LiveFrame {
    /// The magic/version byte (`M`, format version 1).
    public static let magicVersion: UInt8 = 0x4D
    /// The fixed header size in bytes.
    public static let headerSize = 32
}

/// Decodes one binary WebSocket message into a `LiveFrame`, mirroring
/// `decode_frame` in `engine/src/maxd/live/frames.py`.
public func decodeLiveFrame(_ data: Data) throws -> LiveFrame {
    guard data.count >= LiveFrame.headerSize else {
        throw LiveFrameError.tooShort(actual: data.count)
    }
    let magic = data[0]
    guard magic == LiveFrame.magicVersion else {
        throw LiveFrameError.badMagic(magic)
    }
    let reserved = data[3]
    guard reserved == 0 else {
        throw LiveFrameError.reservedByte(reserved)
    }
    guard let stream = LiveStreamKind(rawValue: data[1]) else {
        throw LiveFrameError.unknownStreamKind(data[1])
    }
    guard let frameType = LiveFrameType(rawValue: data[2]) else {
        throw LiveFrameError.unknownFrameType(data[2])
    }
    let sequence = data.bigEndianUInt64(at: 4)
    let captureTimestampMs = data.bigEndianUInt64(at: 12)
    let width = Int(data.bigEndianUInt32(at: 20))
    let height = Int(data.bigEndianUInt32(at: 24))
    let payloadLength = Int(data.bigEndianUInt32(at: 28))
    guard width >= 1 else { throw LiveFrameError.invalidWidth(width) }
    guard height >= 1 else { throw LiveFrameError.invalidHeight(height) }
    let payload = data.dropFirst(LiveFrame.headerSize)
    guard payload.count == payloadLength else {
        throw LiveFrameError.payloadLengthMismatch(expected: payloadLength, actual: payload.count)
    }
    return LiveFrame(
        stream: stream,
        frameType: frameType,
        sequence: sequence,
        captureTimestampMs: captureTimestampMs,
        width: width,
        height: height,
        payload: Data(payload)
    )
}

extension Data {
    fileprivate func bigEndianUInt64(at offset: Int) -> UInt64 {
        withUnsafeBytes { buffer in
            buffer.loadUnaligned(fromByteOffset: offset, as: UInt64.self).bigEndian
        }
    }

    fileprivate func bigEndianUInt32(at offset: Int) -> UInt32 {
        withUnsafeBytes { buffer in
            buffer.loadUnaligned(fromByteOffset: offset, as: UInt32.self).bigEndian
        }
    }
}
