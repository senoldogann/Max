import SwiftUI

/// What the menu bar item says about Max right now.
///
/// The app maps its own connection state to `isConnected` and passes the runs
/// from `GET /v1/runs/active`, so this stays a pure value with no client.
public enum MenuBarStatus: Equatable, Sendable {
    /// Connected, and no run is in flight.
    case idle
    /// Connected, with this many runs in flight.
    case working(count: Int)
    /// maxd is not reachable, so the app knows nothing about runs.
    case notRunning

    /// The status line, in English.
    public var title: String {
        switch self {
        case .idle: return "Max is idle"
        case .working(let count): return "Max is working (\(count) \(count == 1 ? "run" : "runs"))"
        case .notRunning: return "Max is not running"
        }
    }

    /// The glyph shown in the menu bar and next to the status line.
    public var icon: MaxIcon {
        switch self {
        case .idle: return .circleDot
        case .working: return .zap
        case .notRunning: return .alert
        }
    }

    /// The tint of the glyph and of the status line.
    public var tint: MaxTheme.ColorToken {
        switch self {
        case .idle: return .textSecondary
        case .working: return .statusBlue
        case .notRunning: return .destructive
        }
    }

    /// True while at least one run can still be stopped.
    public var hasRuns: Bool {
        if case .working = self { return true }
        return false
    }
}

/// The status for one connection state and one list of active runs.
public func menuBarStatus(isConnected: Bool, activeRuns: [ActiveRun]) -> MenuBarStatus {
    guard isConnected else { return .notRunning }
    guard !activeRuns.isEmpty else { return .idle }
    return .working(count: activeRuns.count)
}
