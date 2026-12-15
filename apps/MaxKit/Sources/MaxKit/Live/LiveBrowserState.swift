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
    /// The socket dropped and the client is retrying. It wins over a
    /// stale frame: a frozen picture must not read as live.
    case reconnecting
    /// The stream finished: `error` is the failure text, or nil on a
    /// normal close. It wins over reconnecting: a finished stream is
    /// never shown as reconnecting.
    case ended(error: String?)
}

/// The browser stream's state, folded from `LiveStreamEvent`s. Pure: the
/// view model owns one and applies each event as it arrives, and the view
/// renders `display`.
public struct LiveBrowserStreamState: Sendable, Equatable {
    public var isIdle = false
    public var hasFrame = false
    public var isReconnecting = false
    /// Whether the stream finished. Kept apart from `endedError`
    /// because a normal close ends with no error.
    public private(set) var isEnded = false
    /// The failure text when the stream ended with an error; nil on a
    /// normal close, and nil while the stream is running.
    public private(set) var endedError: String?
    /// Who holds the run the engine last answered about; nil
    /// until a take-control or hand-back is answered. The owner holding
    /// the run is what lets the view send input into the page.
    public var holder: LiveRunHolder?
    /// The run that answer named; input travels only for that run.
    public var holderRunID: String?

    public init() {}

    /// The state to show, from the events seen so far. Ended wins over
    /// reconnecting; reconnecting wins over a stale frame; idle wins over
    /// a stale frame: the last page stays on screen only while a page is
    /// showing, never as a white frame with a Live caption.
    public var display: LiveBrowserDisplayState {
        if isEnded { return .ended(error: endedError) }
        if isReconnecting { return .reconnecting }
        if isIdle { return .idle }
        if hasFrame { return .live }
        return .waiting
    }

    public mutating func apply(_ event: LiveStreamEvent) {
        switch event {
        case .frame:
            // Frames only flow while a page is showing, so a frame ends idle.
            hasFrame = true
            isIdle = false
            isReconnecting = false
            isEnded = false
            endedError = nil
        case .browserIdle(let idle):
            isIdle = idle
            isReconnecting = false
            isEnded = false
            endedError = nil
        case .reconnecting:
            clearControl()
            isReconnecting = true
            isEnded = false
            endedError = nil
        case .ended(let error):
            clearControl()
            // A finished stream is never reconnecting: the end is what
            // the view shows, with the error when there is one.
            isReconnecting = false
            isEnded = true
            endedError = error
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
    public mutating func applyStreamEnded(errorMessage: String? = nil) {
        apply(.ended(error: errorMessage))
    }

    private mutating func clearControl() {
        // A socket owns its hold. A replacement needs a new control answer,
        // even if its first picture belongs to the same conversation.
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
    ended.applyStreamEnded(errorMessage: errorMessage)
    return LiveStreamEndOutcome(state: ended, errorMessage: errorMessage)
}
