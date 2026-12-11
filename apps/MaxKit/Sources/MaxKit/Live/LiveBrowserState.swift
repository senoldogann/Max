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
        }
    }

    /// The stream closed or failed, with or without an error: the frame
    /// on screen is the last one and must not read as live.
    public mutating func applyStreamEnded() {
        streamEnded = true
    }
}
