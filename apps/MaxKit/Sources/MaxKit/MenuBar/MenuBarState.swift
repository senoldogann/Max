import Foundation

/// What the last poll of `GET /v1/runs/active` found.
public enum MenuBarPoll: Equatable, Sendable {
    /// No poll has finished since the menu opened.
    case unknown
    /// maxd did not answer, or there is no device token to ask it with.
    case notRunning
    /// maxd answered with these runs in flight.
    case reachable([ActiveRun])
}

/// Names one opening of the menu. Work started while the menu was open
/// carries it, so its result is dropped once the menu has closed.
public struct MenuBarOpening: Equatable, Sendable {
    fileprivate let number: Int
}

/// The menu bar item's status and the result of the last stop, kept for
/// one opening of the menu.
///
/// Closing the menu (`forget`) starts a new opening: the bar glyph is only
/// refreshed while the menu is open, so a poll or stop that finishes after
/// the close must not write a status nobody will refresh.
public struct MenuBarState: Equatable, Sendable {
    public private(set) var poll = MenuBarPoll.unknown
    public private(set) var resultText: String?
    public private(set) var opening = MenuBarOpening(number: 0)

    public init() {}

    /// The status line for the last poll.
    public var status: MenuBarStatus {
        menuBarStatus(poll: poll)
    }

    /// Forgets the poll and the stop result, and ends the current opening.
    public mutating func forget() {
        opening = MenuBarOpening(number: opening.number + 1)
        poll = .unknown
        resultText = nil
    }

    /// Keeps a poll's result if the menu is still in the opening it started in.
    public mutating func record(_ poll: MenuBarPoll, from opening: MenuBarOpening) {
        guard opening == self.opening else { return }
        self.poll = poll
    }

    /// Keeps a stop's result, or clears it with nil, if the menu is still in
    /// the opening the stop started in.
    public mutating func recordStopResult(_ text: String?, from opening: MenuBarOpening) {
        guard opening == self.opening else { return }
        resultText = text
    }
}
