import Darwin
import Foundation

/// Runs away from the UI; the installer does not inherit uv settings or credentials.
actor EngineInstallProcess {
    func run(
        _ executable: URL, _ arguments: [String], directory: URL, environment: [String: String],
        log: FileHandle, timeout: Duration
    ) async throws -> Int32 {
        let process = Process()
        process.executableURL = executable
        process.arguments = arguments
        process.currentDirectoryURL = directory
        process.environment = environment
        process.standardOutput = log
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
}
