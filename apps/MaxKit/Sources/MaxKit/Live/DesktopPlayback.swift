import Foundation

/// What the player should do with one desktop frame.
public enum DesktopPlaybackAction: Sendable, Equatable {
    /// Enqueue the frame; a key frame first replaces the format description.
    case enqueue
    /// Drop the frame and ask the engine for a key frame: decoding cannot
    /// continue from here (a delta before any key, or a sequence gap).
    case dropAndRequestKeyFrame
    /// Flush the display layer, drop the frame, and ask for a key frame.
    case flushDropAndRequestKeyFrame
}

/// The desktop player's decode-order state, kept pure so the recovery rules
/// are unit-tested without a display layer.
///
/// Deltas only decode after a key frame, and only in sequence: the engine
/// numbers every published frame, so a gap while playing means a frame the
/// decoder needed never arrived. Either way the only way back is a fresh
/// key frame, which the engine sends on `request_key_frame`.
public struct DesktopPlaybackState: Sendable, Equatable {
    /// The avcC of the key frame decoding currently runs from; nil while
    /// waiting for the first key frame (or after a flush).
    public private(set) var configuration: Data?
    /// The sequence of the last enqueued frame.
    public private(set) var lastSequence: UInt64?

    public init() {
        self.configuration = nil
        self.lastSequence = nil
    }

    public var isPlaying: Bool { configuration != nil }

    /// Feeds one frame and returns what to do with it.
    public mutating func receive(_ frame: DesktopFrame) -> DesktopPlaybackAction {
        if frame.isKeyFrame {
            configuration = frame.configuration
            lastSequence = frame.sequence
            return .enqueue
        }
        guard configuration != nil, let lastSequence else {
            return .dropAndRequestKeyFrame
        }
        guard frame.sequence == lastSequence + 1 else {
            reset()
            return .flushDropAndRequestKeyFrame
        }
        self.lastSequence = frame.sequence
        return .enqueue
    }

    /// Forgets the decode state after a decode error or a return from the
    /// background; the next frame must be a key frame.
    public mutating func reset() {
        configuration = nil
        lastSequence = nil
    }
}
