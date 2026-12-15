import SwiftUI

/// What the menu bar item says about Max right now.
///
/// The app maps its own connection state to `isConnected`, the runs in flight
/// from `GET /v1/runs/active` and the waiting approvals from
/// `GET /v1/approvals?status=pending`, so this stays a pure value with no
/// client. The app polls these for the life of the app, not only while the
/// menu is open: a scheduled run finishes or waits for the owner with no
/// window up.
public enum MenuBarStatus: Equatable, Sendable {
    /// No poll has finished yet, so the app does not know whether maxd answers.
    /// This is not "not running": that needs a failed poll.
    case unknown
    /// Connected, nothing waits for the owner and no run is in flight.
    case idle
    /// Connected, with this many runs in flight.
    case working(count: Int)
    /// Connected, with this many approvals waiting for the owner. It outranks
    /// `working`, because the run that waits is the one the owner has to act on.
    case needsYou(count: Int)
    /// maxd is not reachable, so the app knows nothing about runs.
    case notRunning

    /// The status line, in the current locale.
    public var title: String {
        switch self {
        case .unknown: return "Max"
        case .idle: return String(localized: "Max is idle", table: "MenuBar", bundle: .module)
        case .working(let count):
            return String(localized: "Max is working · \(count) tasks", table: "MenuBar", bundle: .module)
        case .needsYou(let count):
            return String(localized: "Max needs you · \(count) approvals", table: "MenuBar", bundle: .module)
        case .notRunning: return String(localized: "Max is not running", table: "MenuBar", bundle: .module)
        }
    }

    /// A token for this state that no locale changes, so a UI test can ask
    /// for the status without comparing the words the owner reads.
    public var accessibilityToken: String {
        switch self {
        case .unknown: return "unknown"
        case .idle: return "idle"
        case .working: return "working"
        case .needsYou: return "needs-you"
        case .notRunning: return "not-running"
        }
    }

    /// The glyph shown in the menu bar and next to the status line.
    public var icon: MaxIcon {
        switch self {
        case .unknown, .idle: return .circleDot
        case .working: return .zap
        case .needsYou: return .bell
        case .notRunning: return .alert
        }
    }

    /// The status dot badged on the monochrome glyph in the panel, or
    /// nil before the first poll, when nothing is known yet. The glyph
    /// and the status words stay `textPrimary`.
    public var statusDot: MaxTheme.ColorToken? {
        switch self {
        case .unknown: return nil
        case .idle: return .statusGreen
        case .working: return .statusBlue
        case .needsYou: return .statusAmber
        case .notRunning: return .destructive
        }
    }
}

/// The status for one connection state, one list of active runs and the
/// count of approvals waiting for the owner.
///
/// `hasPolled` keeps the first moments honest: before any poll the app shows a
/// neutral "Max" instead of claiming maxd is not running.
public func menuBarStatus(
    hasPolled: Bool, isConnected: Bool, activeRuns: [ActiveRun], needsYou: Int
) -> MenuBarStatus {
    guard hasPolled else { return .unknown }
    guard isConnected else { return .notRunning }
    guard needsYou <= 0 else { return .needsYou(count: needsYou) }
    guard !activeRuns.isEmpty else { return .idle }
    return .working(count: activeRuns.count)
}

/// The Dock badge: the needs-you count, and nothing while none waits. A count
/// of zero clears the badge instead of drawing a "0".
public func dockBadgeLabel(needsYou: Int) -> String? {
    needsYou > 0 ? String(needsYou) : nil
}

/// The menu bar run line's phase: the Mac's half of the Live Activity's
/// phase (task 617), from the runs and approvals the poller already
/// fetches. An active run is only ever starting, working or asking.
public enum MenuBarRunPhase: Equatable, Sendable {
    case starting
    case working
    case asking

    public var title: String {
        switch self {
        case .starting: return String(localized: "Starting", bundle: .module)
        case .working: return String(localized: "Working", bundle: .module)
        case .asking: return String(localized: "Waiting for you", bundle: .module)
        }
    }

    /// A locale-independent token, for UI tests.
    public var accessibilityToken: String {
        switch self {
        case .starting: return "starting"
        case .working: return "working"
        case .asking: return "asking"
        }
    }
}

/// The newest active run's phase, or nil when none is in flight. A waiting
/// approval outranks it; queued is starting, an unknown status working.
public func menuBarRunPhase(activeRuns: [ActiveRun], needsYou: Int) -> MenuBarRunPhase? {
    guard let newest = activeRuns.max(by: { $0.createdAt < $1.createdAt }) else {
        return needsYou > 0 ? .asking : nil
    }
    guard needsYou <= 0 else { return .asking }
    return newest.status == .queued ? .starting : .working
}

/// The question the inline confirmation asks before it stops every run.
public func stopEverythingQuestion(count: Int) -> String {
    String(localized: "Stop \(count) tasks?", table: "MenuBar", bundle: .module)
}
