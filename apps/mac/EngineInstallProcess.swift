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
    /// `resumable` when the rolling-back marker remains for the next try;
    /// false when the rollback finished and only the health check failed,
    /// or when no marker recorded it.
    case rollbackFailed(URL?, resumable: Bool)
    case recoveryBlocked(EngineRollbackError, backup: URL?, engineStopped: Bool)
    case recoveryFilesUnavailable(backup: URL?, engineStopped: Bool)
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
        case .rollbackFailed: self = .rollbackFailed(backup, resumable: false)
        }
    }
}

extension EngineInstallFailure {
    /// The kind `engineInstallFailureStage` maps to the stage the owner sees.
    var kind: EngineInstallFailureKind {
        switch self {
        case .rolledBack: .restored
        case .recoveryBlocked, .recoveryFilesUnavailable: .recoveryStopped
        case .rollbackFailed(_, let resumable): .rollbackFailed(resumable: resumable)
        case .unavailableBundle, .busy, .timedOut, .prepare, .previousFailure, .firstInstallFailed,
             .olderThanDatabase, .databaseUnreadable:
            .failed
        }
    }
}

nonisolated func openEngineInstallLog(near logURL: URL) throws -> FileHandle {
    let directory = logURL.deletingLastPathComponent()
    try FileManager.default.createDirectory(
        at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
    )
    let path = directory.appendingPathComponent("engine-install.log").path
    let descriptor = open(path, O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_WRONLY | O_APPEND, 0o600)
    guard descriptor >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
    var metadata = stat()
    if fstat(descriptor, &metadata) != 0
        || (metadata.st_size > 1_048_576 && ftruncate(descriptor, 0) != 0)
    {
        let error = POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        close(descriptor)
        throw error
    }
    return FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
}
