import Darwin
import Foundation
import MaxKit

/// Runs away from the UI; the installer does not inherit uv settings or credentials.
actor EngineInstallProcess {
    func run(
        _ executable: URL, _ arguments: [String], directory: URL, environment: [String: String],
        log: FileHandle, timeout: Duration, output: Pipe? = nil
    ) async throws -> Int32 {
        let process = Process()
        process.executableURL = executable
        process.arguments = arguments
        process.currentDirectoryURL = directory
        process.environment = environment
        // Only short replies are captured (`maxd --schema-version`); they fit the pipe buffer.
        process.standardOutput = output ?? log
        process.standardError = log
        process.standardInput = FileHandle.nullDevice
        try process.run()
        let deadline = ContinuousClock.now.advanced(by: timeout)
        do {
            while process.isRunning, ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(50))
            }
        } catch {
            if process.isRunning { process.terminate() }
            throw error
        }
        guard !process.isRunning else {
            process.terminate()
            throw EngineInstallFailure.timedOut
        }
        return process.terminationStatus
    }
}

enum EngineInstallFailure: Error, Sendable {
    case unavailableBundle
    case busy
    case timedOut
    case prepare
    case previousFailure
    case rolledBack(URL?)
    case firstInstallFailed(URL?)
    case rollbackFailed(URL?)
    /// The bundled engine knows fewer migrations than the database has; nothing was replaced.
    case olderThanDatabase
    /// The database's schema could not be read, so the guard could not clear the install.
    case databaseUnreadable
}

extension EngineInstallFailure {
    /// The failure the owner sees once a rollback has run; a rollback is never a successful install.
    init(_ verdict: EngineRollbackVerdict, backup: URL?) {
        switch verdict {
        case .rolledBack: self = .rolledBack(backup)
        case .firstInstallFailed: self = .firstInstallFailed(backup)
        case .rollbackFailed: self = .rollbackFailed(backup)
        }
    }
}
