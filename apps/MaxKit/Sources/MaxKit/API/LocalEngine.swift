#if os(macOS) || targetEnvironment(simulator)
import Foundation

/// The loopback address of the local maxd.
///
/// maxd listens on 127.0.0.1:8770. In test mode `MAX_PORT` moves it, so the UI
/// tests can run their maxd beside the owner's; the app follows the same
/// variable under the same gate, `MAX_TEST_MODE=1`. Compiled for macOS and the
/// iOS Simulator only, like `LocalDeviceToken`.
public enum LocalEngine {
    public static let defaultPort = 8770

    /// The maxd base URL for this environment: the default port, or the test
    /// runner's `MAX_PORT`.
    public static func baseURL(environment: [String: String]) -> URL {
        let port = port(environment: environment)
        guard let url = URL(string: "http://127.0.0.1:\(port)") else {
            preconditionFailure("no loopback URL for port \(port)")
        }
        return url
    }

    /// The port from `MAX_PORT` in test mode, else the default.
    ///
    /// Outside `MAX_TEST_MODE=1` the variable is not read at all: MaxAgent
    /// starts maxd without it, so a `MAX_PORT` left in the host environment
    /// (`launchctl setenv`) would point the owner's app away from their maxd,
    /// or stop it at launch. In test mode a value that is not a port stops the
    /// app: only a test runner sets it.
    public static func port(environment: [String: String]) -> Int {
        let testMode = (environment["MAX_TEST_MODE"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard testMode == "1" else { return defaultPort }
        let raw = (environment["MAX_PORT"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return defaultPort }
        guard let port = Int(raw), (1...65535).contains(port) else {
            preconditionFailure("MAX_PORT must be a port in 1...65535, got '\(raw)'")
        }
        return port
    }

    /// The connection screen the screen tour asked for, or nil to connect
    /// for real. Starting is gone before a screenshot can be taken and a
    /// needs-update maxd cannot be fixtured (the tour's maxd matches the
    /// app by construction), so the tour pins the screen instead
    /// (`MAX_TOUR_CONNECTION`, task 665). Same gate as `MAX_PORT`: outside
    /// `MAX_TEST_MODE=1` the variable is not read at all, and in test mode
    /// an unknown value stops the app, because only a test runner sets it.
    public static func tourConnectionFixture(environment: [String: String]) -> TourConnectionFixture? {
        let testMode = (environment["MAX_TEST_MODE"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard testMode == "1" else { return nil }
        let raw = (environment["MAX_TOUR_CONNECTION"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return nil }
        guard let fixture = TourConnectionFixture(rawValue: raw) else {
            preconditionFailure("MAX_TOUR_CONNECTION must name a tour screen, got '\(raw)'")
        }
        return fixture
    }
}

/// A connection screen the Mac screen tour can pin (task 665); the raw
/// values are the `MAX_TOUR_CONNECTION` spellings and the tour's page names.
public enum TourConnectionFixture: String, CaseIterable, Sendable {
    case starting
    case notRunning = "not-running"
    case needsUpdate = "needs-update"
}
#endif
