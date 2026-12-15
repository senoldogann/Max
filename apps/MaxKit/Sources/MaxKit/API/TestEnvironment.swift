#if os(macOS) || targetEnvironment(simulator)
import Foundation

/// The one rule for the app's test-only environment variables, `MAX_PORT` and
/// `MAX_DATA_DIR`: read only with `MAX_TEST_MODE=1`, and a number is ASCII
/// digits only.
///
/// A `launchctl setenv` on the host reaches every app the owner starts, while
/// MaxAgent's maxd is started without these variables. Outside test mode they
/// are not read at all, so the owner's app stays on the default port and data
/// directory. In test mode a value maxd would refuse stops the app as well:
/// only a test runner sets these (task 382).
///
/// maxd reads the same variables with the same rule in
/// `engine/src/maxd/settings.py`: Python's `int()` also takes underscores,
/// signs and non-ASCII digits, Swift's `Int()` takes a sign, so both sides
/// take ASCII digits only.
public enum TestEnvironment {
    /// Whether the environment says it is a test run: `MAX_TEST_MODE=1`.
    public static func isTestMode(_ environment: [String: String]) -> Bool {
        let value = (environment["MAX_TEST_MODE"] ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return value == "1"
    }

    /// The trimmed value of a test-only variable, or nil outside test mode
    /// and when the variable is unset or empty.
    public static func value(_ name: String, environment: [String: String]) -> String? {
        guard isTestMode(environment) else { return nil }
        let raw = (environment[name] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return raw.isEmpty ? nil : raw
    }

    /// A number written as ASCII digits only (`0` to `9`), the one form both
    /// maxd and the app accept.
    public static func parseASCIIInteger(_ raw: String) -> Int? {
        guard !raw.isEmpty, raw.allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
        return Int(raw)
    }
}
#endif
