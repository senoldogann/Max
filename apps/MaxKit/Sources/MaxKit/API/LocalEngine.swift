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
}
#endif
