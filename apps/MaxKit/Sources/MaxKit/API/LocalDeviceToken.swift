#if os(macOS) || targetEnvironment(simulator)
import Foundation

/// Errors reading the Mac app's own device token file.
public enum LocalDeviceTokenError: Error, Equatable {
    case missingFile(URL)
    case emptyToken(URL)
    case unreadable(URL, String)
}

extension LocalDeviceTokenError: LocalizedError {
    public var errorDescription: String? {
        switch self {
        case .missingFile(let url):
            return String(localized: "no local device token at \(url.path)", table: "API", bundle: .module)
        case .emptyToken(let url):
            return String(localized: "local device token at \(url.path) is empty", table: "API", bundle: .module)
        case .unreadable(let url, let detail):
            return String(localized: "could not read the local device token at \(url.path): \(detail)", table: "API", bundle: .module)
        }
    }
}

/// The Mac app's own device token, kept in a 0600 file next to the store.
///
/// maxd writes its plaintext to `<data dir>/local-device-token` at startup.
/// The data directory defaults to `~/Library/Application Support/Max` and
/// `MAX_DATA_DIR` overrides it, matching the engine's settings. Compiled
/// for macOS and for the iOS Simulator only, which shares the Mac's
/// filesystem; a device build never sees this type.
public enum LocalDeviceToken {
    public static let fileName = "local-device-token"

    /// Reads the token, trimming the trailing newline maxd writes.
    ///
    /// Pass `defaultDataDirectory()` for the engine's own directory.
    public static func read(dataDirectory: URL) throws -> String {
        let url = dataDirectory.appendingPathComponent(fileName)
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw LocalDeviceTokenError.missingFile(url)
        }
        let raw: String
        do {
            raw = try String(contentsOf: url, encoding: .utf8)
        } catch {
            throw LocalDeviceTokenError.unreadable(url, error.localizedDescription)
        }
        let token = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !token.isEmpty else {
            throw LocalDeviceTokenError.emptyToken(url)
        }
        return token
    }

    /// The engine's default data directory, or the `MAX_DATA_DIR` override
    /// in test mode only, like `MAX_PORT` (see `TestEnvironment`).
    public static func defaultDataDirectory(
        environment: [String: String] = ProcessInfo.processInfo.environment
    ) -> URL {
        if let override = TestEnvironment.value("MAX_DATA_DIR", environment: environment) {
            return URL(fileURLWithPath: (override as NSString).expandingTildeInPath)
        }
        #if os(macOS)
            return FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/Max")
        #else
            // The Simulator only: without the override this is the app
            // container, where no token file exists, so the read fails and
            // the app reports why. The lead passes MAX_DATA_DIR instead.
            return URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support/Max")
        #endif
    }
}
#endif
