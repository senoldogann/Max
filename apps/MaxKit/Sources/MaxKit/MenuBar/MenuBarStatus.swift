import SwiftUI

/// What the menu bar item says about Max right now.
///
/// The app maps its own connection state to `isConnected` and passes the runs
/// from `GET /v1/runs/active`, so this stays a pure value with no client.
public enum MenuBarStatus: Equatable, Sendable {
    /// No poll has finished yet, so the app does not know whether maxd answers.
    /// This is not "not running": that needs a failed poll.
    case unknown
    /// Connected, and no run is in flight.
    case idle
    /// Connected, with this many runs in flight.
    case working(count: Int)
    /// maxd is not reachable, so the app knows nothing about runs.
    case notRunning

    /// The status line, in the current locale.
    public var title: String {
        switch self {
        case .unknown: return "Max"
        case .idle: return String(localized: "Max is idle", bundle: .module)
        case .working(let count):
            return String(localized: "Max is working · \(count) tasks", bundle: .module)
        case .notRunning: return String(localized: "Max is not running", bundle: .module)
        }
    }

    /// The glyph shown in the menu bar and next to the status line.
    public var icon: MaxIcon {
        switch self {
        case .unknown, .idle: return .circleDot
        case .working: return .zap
        case .notRunning: return .alert
        }
    }

    /// The tint of the glyph. The status words stay `textPrimary`, so an
    /// idle Max does not read as disabled.
    public var tint: MaxTheme.ColorToken {
        switch self {
        case .unknown: return .textTertiary
        case .idle: return .textSecondary
        case .working: return .statusBlue
        case .notRunning: return .destructive
        }
    }

    /// True while at least one run can still be stopped.
    public var hasRuns: Bool {
        runCount > 0
    }

    /// The number of runs in flight, or 0 when the status does not know of any.
    public var runCount: Int {
        if case .working(let count) = self { return count }
        return 0
    }
}

/// The status for one connection state and one list of active runs.
///
/// `hasPolled` keeps the first moments honest: before any poll the app shows a
/// neutral "Max" instead of claiming maxd is not running.
public func menuBarStatus(
    hasPolled: Bool, isConnected: Bool, activeRuns: [ActiveRun]
) -> MenuBarStatus {
    guard hasPolled else { return .unknown }
    guard isConnected else { return .notRunning }
    guard !activeRuns.isEmpty else { return .idle }
    return .working(count: activeRuns.count)
}

/// The question the inline confirmation asks before it stops every run.
public func stopEverythingQuestion(count: Int) -> String {
    String(localized: "Stop \(count) tasks?", bundle: .module)
}
