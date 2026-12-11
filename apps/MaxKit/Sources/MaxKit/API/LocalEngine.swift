#if os(macOS) || targetEnvironment(simulator)
import Foundation

/// The loopback address of the local maxd.
///
/// maxd listens on 127.0.0.1:8770. In test mode `MAX_PORT` moves it, so the UI
/// tests can run their maxd beside the owner's; the app follows the same
/// variable, as it follows `MAX_DATA_DIR` for the token file. Compiled for
/// macOS and the iOS Simulator only, like `LocalDeviceToken`.
public enum LocalEngine {
    public static let defaultPort = 8770

    /// The maxd base URL for this environment: the default port, or `MAX_PORT`.
    public static func baseURL(environment: [String: String]) -> URL {
        let port = port(environment: environment)
        guard let url = URL(string: "http://127.0.0.1:\(port)") else {
            preconditionFailure("no loopback URL for port \(port)")
        }
        return url
    }

    /// The port from `MAX_PORT`, or the default when it is unset or empty. A
    /// value that is not a port stops the app: only a test runner sets it.
    public static func port(environment: [String: String]) -> Int {
        let raw = (environment["MAX_PORT"] ?? "").trimmingCharacters(in: .whitespaces)
        guard !raw.isEmpty else { return defaultPort }
        guard let port = Int(raw), (1...65535).contains(port) else {
            preconditionFailure("MAX_PORT must be a port in 1...65535, got '\(raw)'")
        }
        return port
    }
}
#endif
