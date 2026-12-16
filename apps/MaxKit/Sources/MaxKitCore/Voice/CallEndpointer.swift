import Foundation
/// One frame of captured audio, measured after echo cancellation
/// (task 618 slice 2b). The adapter measures; this file only judges.
public struct CallAudioFrame: Equatable, Sendable {
    /// RMS level in dBFS of the post-cancellation capture.
    public var levelDB: Double
    public var milliseconds: Int
    /// Max's own voice is playing, so any echo the canceller missed is
    /// in this frame and the onset bar is higher.
    public var maxPlaying: Bool
    public init(levelDB: Double, milliseconds: Int, maxPlaying: Bool) {
        self.levelDB = levelDB
        self.milliseconds = milliseconds
        self.maxPlaying = maxPlaying
    }
}

/// What the endpointer decided. `duckPlayback` is the candidate stage:
/// playback ducks while the onset is still being confirmed, and comes
/// back with `unduckPlayback` when the candidate was a cough or a door.
/// `speechOnset` is confirmed speech and feeds the turn machine; the
/// adapter hands the recognizer `preRollMilliseconds` of audio from
/// before the confirmation, so the first word is not clipped.
public enum CallEndpointEvent: Equatable, Sendable {
    case duckPlayback, unduckPlayback
    case speechOnset(preRollMilliseconds: Int)
    case ownerTurnEnded(speechMilliseconds: Int)
}

/// Pure endpointing for a spoken call: onset, barge-in ducking and
/// turn-end judgement over measured frames. No audio, words or clock;
/// the budgets are in frame time, so the adapter's frame size is the
/// only latency added. Ducking is decided at 120 ms of candidate
/// speech (budget 250 ms) and a confirmed onset at 260 ms (playback
/// fully stopped within the 400 ms budget). A cough or a door slam is
/// loud but short, so it ducks and unducks without ever starting a
/// turn; speech addressed to someone else cannot be told apart by
/// level alone and is measured on device, not solved here.
public struct CallEndpointer: Equatable, Sendable {
    /// How much pre-onset audio the adapter keeps and hands over.
    public static let preRollMilliseconds = 300
    static let duckAfterMilliseconds = 120
    static let onsetAfterMilliseconds = 260
    static let candidateGapMilliseconds = 60
    static let hangoverMilliseconds = 800
    /// Capture starts by measuring the room, so steady noise is the
    /// floor and not a turn. The owner just tapped; half a second of
    /// listening first costs nothing and the pre-roll covers it.
    static let warmupMilliseconds = 500
    /// A turn this long is room noise the floor missed, not speech.
    static let longestTurnMilliseconds = 90_000
    static let listeningMarginDB = 12.0
    static let playingMarginDB = 18.0
    static let silenceMarginDB = 6.0
    /// Nothing quieter than this starts a turn, however quiet the room.
    static let quietestOnsetDB = -48.0
    static let quietestSilenceDB = -50.0

    private enum Phase: Equatable, Sendable {
        case idle
        case candidate(voiced: Int, gap: Int, ducked: Bool)
        case speaking(voiced: Int, silence: Int)
    }
    private var phase: Phase = .idle
    private var noiseFloorDB = -60.0
    private var warmupRemainingMilliseconds = CallEndpointer.warmupMilliseconds
    private var warmupQuietestDB = Double.infinity
    private var bufferedMilliseconds = 0
    public init() {}

    /// Judges one frame and returns the decisions it caused, in order.
    public mutating func feed(_ frame: CallAudioFrame) -> [CallEndpointEvent] {
        switch phase {
        case .idle:
            return feedIdle(frame)
        case .candidate:
            return feedCandidate(frame)
        case .speaking:
            return feedSpeaking(frame)
        }
    }

    /// Capture stopped (mute, secret card, interruption): any candidate
    /// or half turn is dropped, and a duck is always handed back. The
    /// noise floor stays; the room did not change.
    public mutating func reset() -> [CallEndpointEvent] {
        var events: [CallEndpointEvent] = []
        if case .candidate(_, _, let ducked) = phase, ducked {
            events.append(.unduckPlayback)
        }
        phase = .idle
        bufferedMilliseconds = 0
        return events
    }

    private func onsetThresholdDB(maxPlaying: Bool) -> Double {
        let margin = maxPlaying ? Self.playingMarginDB : Self.listeningMarginDB
        return max(noiseFloorDB + margin, Self.quietestOnsetDB)
    }

    private mutating func feedIdle(_ frame: CallAudioFrame) -> [CallEndpointEvent] {
        bufferedMilliseconds = min(
            Self.preRollMilliseconds, bufferedMilliseconds + frame.milliseconds)
        if warmupRemainingMilliseconds > 0 {
            warmupRemainingMilliseconds -= frame.milliseconds
            warmupQuietestDB = min(warmupQuietestDB, frame.levelDB)
            if warmupRemainingMilliseconds <= 0 {
                noiseFloorDB = warmupQuietestDB
            }
            return []
        }
        guard frame.levelDB >= onsetThresholdDB(maxPlaying: frame.maxPlaying) else {
            adaptNoiseFloor(toward: frame)
            return []
        }
        phase = .candidate(voiced: frame.milliseconds, gap: 0, ducked: false)
        return advanceCandidate(frame)
    }

    private mutating func feedCandidate(_ frame: CallAudioFrame) -> [CallEndpointEvent] {
        guard case .candidate(var voiced, var gap, let ducked) = phase else { return [] }
        bufferedMilliseconds = min(
            Self.preRollMilliseconds, bufferedMilliseconds + frame.milliseconds)
        if frame.levelDB >= onsetThresholdDB(maxPlaying: frame.maxPlaying) {
            voiced += frame.milliseconds
            gap = 0
        } else {
            gap += frame.milliseconds
            if gap > Self.candidateGapMilliseconds {
                // A cough or a door: loud, short, never a turn.
                phase = .idle
                return ducked ? [.unduckPlayback] : []
            }
        }
        phase = .candidate(voiced: voiced, gap: gap, ducked: ducked)
        return advanceCandidate(frame)
    }

    /// Duck and onset decisions for a candidate that just grew.
    private mutating func advanceCandidate(_ frame: CallAudioFrame) -> [CallEndpointEvent] {
        guard case .candidate(let voiced, let gap, var ducked) = phase else { return [] }
        var events: [CallEndpointEvent] = []
        if frame.maxPlaying, !ducked, voiced >= Self.duckAfterMilliseconds {
            ducked = true
            events.append(.duckPlayback)
        }
        if voiced >= Self.onsetAfterMilliseconds {
            phase = .speaking(voiced: voiced, silence: 0)
            events.append(.speechOnset(preRollMilliseconds: bufferedMilliseconds))
        } else {
            phase = .candidate(voiced: voiced, gap: gap, ducked: ducked)
        }
        return events
    }

    private mutating func feedSpeaking(_ frame: CallAudioFrame) -> [CallEndpointEvent] {
        guard case .speaking(var voiced, var silence) = phase else { return [] }
        let silenceThreshold = max(noiseFloorDB + Self.silenceMarginDB, Self.quietestSilenceDB)
        if frame.levelDB >= silenceThreshold {
            voiced += frame.milliseconds
            silence = 0
        } else {
            silence += frame.milliseconds
        }
        // Short pauses and a cough mid-turn never end it; only a real
        // hangover of silence does, or the longest-turn cap.
        guard silence >= Self.hangoverMilliseconds
            || voiced + silence >= Self.longestTurnMilliseconds
        else {
            phase = .speaking(voiced: voiced, silence: silence)
            return []
        }
        phase = .idle
        bufferedMilliseconds = 0
        return [.ownerTurnEnded(speechMilliseconds: voiced)]
    }

    /// The floor follows the room while nobody is speaking: down fast,
    /// up slow, so a door slam does not raise the bar for the owner.
    private mutating func adaptNoiseFloor(toward frame: CallAudioFrame) {
        let rate = frame.levelDB < noiseFloorDB ? 0.2 : 0.05
        let weight = min(1.0, Double(frame.milliseconds) / 20.0 * rate)
        noiseFloorDB += (frame.levelDB - noiseFloorDB) * weight
    }
}
