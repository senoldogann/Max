import Foundation

/// What the browser live view shows. Derived from stream events only:
/// the engine reports when the page goes blank, so no timer is involved.
public enum LiveBrowserDisplayState: Sendable, Equatable {
    /// No frame and no idle report yet: the stream is still starting.
    case waiting
    /// The engine reports no page, or only a blank page.
    case idle
    /// A page is showing.
    case live
    /// The stream ended or failed: the last frame is stale, so no Live
    /// caption and no frame, even though one arrived before the end.
    case ended
}

/// The browser stream's state, folded from `LiveStreamEvent`s. Pure: the
/// view model owns one and applies each event as it arrives, and the view
/// renders `display`.
public struct LiveBrowserStreamState: Sendable, Equatable {
    public var isIdle = false
    public var hasFrame = false
    /// True once the stream ended or failed, until a new frame arrives.
    public var streamEnded = false
    /// Who holds the run the engine last answered about; nil
    /// until a take-control or hand-back is answered. The owner holding
    /// the run is what lets the view send input into the page.
    public var holder: LiveRunHolder?
    /// The run that answer named; input travels only for that run.
    public var holderRunID: String?

    public init() {}

    /// The state to show, from the events seen so far. Idle wins over a
    /// stale frame: the last page stays on screen only while a page is
    /// showing, never as a white frame with a Live caption. An ended
    /// stream wins over both, so a frozen frame never keeps the Live dot.
    public var display: LiveBrowserDisplayState {
        if streamEnded { return .ended }
        if isIdle { return .idle }
        if hasFrame { return .live }
        return .waiting
    }

    public mutating func apply(_ event: LiveStreamEvent) {
        switch event {
        case .frame:
            // Frames only flow while a page is showing, so a frame ends
            // idle and revives a stream that had ended.
            hasFrame = true
            isIdle = false
            streamEnded = false
        case .browserIdle(let idle):
            isIdle = idle
        case .control(let holder, let runID):
            self.holder = holder
            holderRunID = runID
        case .inputRefused:
            // The model words the refusal; the picture state is unchanged.
            break
        }
    }

    /// The stream closed or failed, with or without an error: the frame
    /// on screen is the last one and must not read as live.
    public mutating func applyStreamEnded() {
        streamEnded = true
        // The connection closing hands every held run back, so the view
        // no longer holds anything once its stream is over.
        holder = nil
        holderRunID = nil
    }
}

/// What the live view shows once one stream's task is over: the stream
/// state, and the error text when it ended in an error.
struct LiveStreamEndOutcome: Sendable, Equatable {
    let state: LiveBrowserStreamState
    let errorMessage: String?
}

/// What the end of the stream of one generation means for the view.
/// A task of an older generation is winding down after a retry started a
/// new stream: its end is dropped (nil), so it never marks the new stream
/// ended. The current generation's end, clean or with an error text,
/// marks the stream ended and keeps the error for the notice.
func liveStreamEnd(
    state: LiveBrowserStreamState, generation: Int, current: Int, errorMessage: String?
) -> LiveStreamEndOutcome? {
    guard generation == current else { return nil }
    var ended = state
    ended.applyStreamEnded()
    return LiveStreamEndOutcome(state: ended, errorMessage: errorMessage)
}
