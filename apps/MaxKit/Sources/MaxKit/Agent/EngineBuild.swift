import Foundation

/// The build id `bundle_engine.sh` writes into the bundled engine: a SHA-256 over the engine
/// source, lockfile and Python pin. The updater installs whenever it differs from the installed
/// receipt, so an engine change reaches the Mac even when the marketing version stays the same.
public enum EngineBuild {
    /// Where the build id sits inside an engine tree; maxd reads the same file from its package.
    public static let relativePath = "src/maxd/build-id"

    /// Reads the build id of the engine tree at `engine`; a missing or empty file throws.
    public static func read(engine: URL) throws -> String {
        let file = engine.appendingPathComponent(relativePath)
        let build = try String(contentsOf: file, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !build.isEmpty else { throw EngineBuildError.empty(file) }
        return build
    }
}

public enum EngineBuildError: Error, Equatable {
    case empty(URL)
}

public enum EngineInstallDecision: Equatable, Sendable {
    case current
    case install
}

/// A settled tree with a runnable maxd and the bundled build is current. A receipt written
/// before build ids holds the marketing version, which never equals a build id, so such a
/// tree installs once.
public func engineInstallDecision(
    installed: String?, bundled: String, pending: Bool, hasExecutable: Bool
) -> EngineInstallDecision {
    !pending && hasExecutable && installed == bundled ? .current : .install
}

/// Whether a running engine is the tree whose receipt holds `expected`. An engine that
/// reports a build must report exactly that build; an engine from before build ids reports
/// none, and its receipt holds the marketing version it reports.
public func engineReportMatches(expected: String, engineVersion: String, engineBuild: String?) -> Bool {
    if let engineBuild { return engineBuild == expected }
    return engineVersion == expected
}
