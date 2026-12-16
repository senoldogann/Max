import Foundation
/// The pure turn-taking machine for a spoken call (task 618 slice 2a,
/// docs/architecture/voice.md). Lanes are adapters: they feed events and
/// carry out effects. No audio, words or clock here; adapters log
/// transitions as counts and durations only. Three orthogonal dimensions,
/// because the owner can speak while a run works and Max speaks over both.
public struct CallTurnState: Equatable, Sendable {
    public enum Turn: Equatable, Sendable {
        case idle, starting, listening, ownerSpeaking, thinking, maxSpeaking, ending
    }
    public enum Work: Equatable, Sendable {
        case none, working, approvalWaiting
    }
    public enum Connection: Equatable, Sendable {
        case connected, muted, interrupted, dropped
    }
    public var turn: Turn = .idle
    public var work: Work = .none
    public var connection: Connection = .connected
    /// Mute survives interruption/drop: resume never reopens a muted mic.
    public var resumeMuted = false
    /// A secret card holds the microphone muted until it closes.
    public var secretCardOpen = false
    public init() {}
}
/// Why a call ended or a wait failed: its own name, never generic silence.

public enum CallVerdict: Equatable, Sendable {
    case endedByOwner, heardNothing, silentMicrophone
    case laneNeverAnswered, startFailed, startTimedOut
    case replyTimedOut, workTimedOut
}

public enum CallTurnEvent: Equatable, Sendable {
    /// Only the owner's hand starts a call; a schedule never does.
    case startRequested(byOwner: Bool), started, startFailed
    case speechOnset, ownerTurnEnded, replyAudioStarted
    case replyFinishedWithoutAudio, playbackDrained
    /// The spoken "stop speaking" control. It never stops work.
    case stopSpeaking, workStarted, approvalWaiting
    case approvalResolved, workFinished, secretCardOpened
    case secretCardClosed, mute, unmute
    case interrupted
    /// Only the owner's tap leaves an interruption, never a spoken resume.
    case resumeTapped, dropped
    /// The lane came back after a fresh ticket; the old one is never replayed.
    case resumed, endRequested, ended
    case idleExpired(CallVerdict), startingTimedOut, thinkingTimedOut
    case workingTimedOut
}

public enum CallTurnEffect: Equatable, Sendable {
    case startCapture, stopCapture, duckPlayback
    /// Stop playback and drop its queue; the unspoken tail never resumes.
    case stopPlaybackAndDropQueue
    /// The transcript marks as heard only what the endpoint actually played.
    case markHeardOnlyWhatPlayed, cancelPendingReply, discardPreRoll
    case announceApprovalWaiting, announceTypeTheSecret
    /// A dropped lane is announced, fallback offered, never switched silently.
    case offerFallbackLaneOrEnd, announceFailure(CallVerdict), endCall(CallVerdict)
}

/// One transition. Inapplicable events change nothing, so a late adapter
/// callback cannot resurrect a call that already ended.
public func callTurnTransition(
    _ state: CallTurnState, _ event: CallTurnEvent
) -> (state: CallTurnState, effects: [CallTurnEffect]) {
    switch event {
    case .startRequested, .started, .startFailed, .endRequested, .idleExpired, .ended,
         .startingTimedOut:
        return callLifecycleTransition(state, event)
    case .speechOnset, .ownerTurnEnded, .replyAudioStarted, .replyFinishedWithoutAudio,
         .playbackDrained, .stopSpeaking, .thinkingTimedOut:
        return callSpeechTransition(state, event)
    case .workStarted, .approvalWaiting, .approvalResolved, .workFinished, .workingTimedOut:
        return callWorkTransition(state, event)
    case .secretCardOpened, .secretCardClosed, .mute, .unmute:
        return callMicrophoneTransition(state, event)
    case .interrupted, .resumeTapped, .dropped, .resumed:
        return callLinkTransition(state, event)
    }
}

/// Starting and ending a call.
private func callLifecycleTransition(
    _ state: CallTurnState, _ event: CallTurnEvent
) -> (state: CallTurnState, effects: [CallTurnEffect]) {
    var next = state
    let live = state.turn != .idle && state.turn != .ending
    let canHear = state.connection == .connected
    switch event {
    case .startRequested(let byOwner):
        guard state.turn == .idle, byOwner else { return (state, []) }
        next.turn = .starting
        return (next, [])
    case .started:
        guard state.turn == .starting else { return (state, []) }
        next.turn = .listening
        return (next, canHear ? [.startCapture] : [])
    case .startFailed:
        guard state.turn == .starting else { return (state, []) }
        next.turn = .ending
        return (next, [.endCall(.startFailed)])
    case .endRequested:
        guard live else { return (state, []) }
        next.turn = .ending
        return (next, [.stopPlaybackAndDropQueue, .stopCapture, .endCall(.endedByOwner)])
    case .idleExpired(let verdict):
        // A work call in flight is not idle.
        guard live, state.work == .none else { return (state, []) }
        next.turn = .ending
        return (next, [.stopPlaybackAndDropQueue, .stopCapture, .endCall(verdict)])
    case .ended:
        guard state.turn == .ending else { return (state, []) }
        return (CallTurnState(), [])
    case .startingTimedOut:
        guard state.turn == .starting else { return (state, []) }
        next.turn = .ending
        return (next, [.announceFailure(.startTimedOut), .endCall(.startTimedOut)])
    default:
        return (state, [])
    }
}

/// Whose turn it is to speak, including barge-in.
private func callSpeechTransition(
    _ state: CallTurnState, _ event: CallTurnEvent
) -> (state: CallTurnState, effects: [CallTurnEffect]) {
    var next = state
    let canHear = state.connection == .connected
    switch event {
    case .speechOnset:
        guard canHear else { return (state, []) }
        switch state.turn {
        case .listening:
            next.turn = .ownerSpeaking
            return (next, [])
        case .maxSpeaking:
            // Barge-in: duck first, then stop and drop the queue. Work is
            // untouched; this stops the voice, not the run.
            next.turn = .ownerSpeaking
            return (next, [.duckPlayback, .stopPlaybackAndDropQueue, .markHeardOnlyWhatPlayed])
        case .thinking:
            next.turn = .ownerSpeaking
            return (next, [.cancelPendingReply])
        default:
            return (state, [])
        }
    case .ownerTurnEnded:
        guard state.turn == .ownerSpeaking else { return (state, []) }
        next.turn = .thinking
        return (next, [])
    case .replyAudioStarted:
        // From thinking for the answer, or from listening for a fixed
        // status sentence while work runs. Mute silences the microphone,
        // not playback; an interruption or a drop silences both.
        guard state.connection == .connected || state.connection == .muted,
            state.turn == .thinking || state.turn == .listening
        else { return (state, []) }
        next.turn = .maxSpeaking
        return (next, [])
    case .replyFinishedWithoutAudio:
        guard state.turn == .thinking else { return (state, []) }
        next.turn = .listening
        return (next, [])
    case .playbackDrained:
        guard state.turn == .maxSpeaking else { return (state, []) }
        next.turn = .listening
        return (next, [])
    case .stopSpeaking:
        if state.turn == .thinking {
            next.turn = .listening
            return (next, [.cancelPendingReply])
        }
        guard state.turn == .maxSpeaking else { return (state, []) }
        next.turn = .listening
        return (next, [.stopPlaybackAndDropQueue, .markHeardOnlyWhatPlayed])
    case .thinkingTimedOut:
        guard state.turn == .thinking else { return (state, []) }
        next.turn = .listening
        return (next, [.announceFailure(.replyTimedOut)])
    default:
        return (state, [])
    }
}

/// The run behind the call; the voice never stops it.
private func callWorkTransition(
    _ state: CallTurnState, _ event: CallTurnEvent
) -> (state: CallTurnState, effects: [CallTurnEffect]) {
    var next = state
    let live = state.turn != .idle && state.turn != .ending
    switch event {
    case .workStarted:
        guard live, state.work == .none else { return (state, []) }
        next.work = .working
        return (next, [])
    case .approvalWaiting:
        guard live, state.work == .working else { return (state, []) }
        next.work = .approvalWaiting
        return (next, [.announceApprovalWaiting])
    case .approvalResolved:
        guard live, state.work == .approvalWaiting else { return (state, []) }
        next.work = .working
        return (next, [])
    case .workFinished:
        guard state.work != .none else { return (state, []) }
        next.work = .none
        return (next, [])
    case .workingTimedOut:
        guard live, state.work != .none else { return (state, []) }
        next.work = .none
        if state.turn == .thinking { next.turn = .listening }
        return (next, [.announceFailure(.workTimedOut)])
    default:
        return (state, [])
    }
}

/// Mute and the secret card, which hold the microphone closed.
private func callMicrophoneTransition(
    _ state: CallTurnState, _ event: CallTurnEvent
) -> (state: CallTurnState, effects: [CallTurnEffect]) {
    var next = state
    let live = state.turn != .idle && state.turn != .ending
    switch event {
    case .secretCardOpened:
        guard live, !state.secretCardOpen else { return (state, []) }
        next.secretCardOpen = true
        if state.turn == .ownerSpeaking { next.turn = .listening }
        if state.connection == .connected { next.connection = .muted }
        return (next, [.stopCapture, .discardPreRoll, .announceTypeTheSecret])
    case .secretCardClosed:
        guard state.secretCardOpen else { return (state, []) }
        next.secretCardOpen = false
        return (next, [])
    case .mute:
        guard live, state.connection == .connected else { return (state, []) }
        next.connection = .muted
        // A half-spoken turn is dropped, never sent.
        if state.turn == .ownerSpeaking { next.turn = .listening }
        return (next, [.stopCapture, .discardPreRoll])
    case .unmute:
        guard live, state.connection == .muted, !state.secretCardOpen
        else { return (state, []) }
        next.connection = .connected
        return (next, [.startCapture])
    default:
        return (state, [])
    }
}

/// Interruptions and drops; nothing resumes on its own.
private func callLinkTransition(
    _ state: CallTurnState, _ event: CallTurnEvent
) -> (state: CallTurnState, effects: [CallTurnEffect]) {
    var next = state
    let live = state.turn != .idle && state.turn != .ending
    switch event {
    case .interrupted:
        guard live, state.connection != .interrupted else { return (state, []) }
        next.resumeMuted = state.connection == .muted || state.secretCardOpen
        next.connection = .interrupted
        if state.turn == .maxSpeaking || state.turn == .ownerSpeaking {
            next.turn = .listening
        }
        return (next, [.stopPlaybackAndDropQueue, .stopCapture])
    case .resumeTapped:
        guard live, state.connection == .interrupted else { return (state, []) }
        next.connection = state.resumeMuted ? .muted : .connected
        next.resumeMuted = false
        if next.turn == .thinking { next.turn = .listening }
        return (next, next.connection == .connected ? [.startCapture] : [])
    case .dropped:
        guard live, state.connection != .dropped else { return (state, []) }
        next.resumeMuted = state.connection == .muted || state.secretCardOpen
        next.connection = .dropped
        if state.turn == .maxSpeaking || state.turn == .ownerSpeaking {
            next.turn = .listening
        }
        return (next, [.stopPlaybackAndDropQueue, .stopCapture, .offerFallbackLaneOrEnd])
    case .resumed:
        guard live, state.connection == .dropped else { return (state, []) }
        next.connection = state.resumeMuted ? .muted : .connected
        next.resumeMuted = false
        if next.turn == .thinking { next.turn = .listening }
        return (next, next.connection == .connected ? [.startCapture] : [])
    default:
        return (state, [])
    }
}
