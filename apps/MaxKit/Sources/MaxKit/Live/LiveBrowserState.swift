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
}

/// The browser stream's state, folded from `LiveStreamEvent`s. Pure: the
/// view model owns one and applies each event as it arrives, and the view
/// renders `display`.
public struct LiveBrowserStreamState: Sendable, Equatable {
    public var isIdle = false
    public var hasFrame = false

    public init() {}

    /// The state to show, from the events seen so far. Idle wins over a
    /// stale frame: the last page stays on screen only while a page is
    /// showing, never as a white frame with a Live caption.
    public var display: LiveBrowserDisplayState {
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
        case .browserIdle(let idle):
            isIdle = idle
        }
    }
}
