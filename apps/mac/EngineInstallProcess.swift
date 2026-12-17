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
        // Only short replies are captured by `output` (`maxd --schema-version`); other
        // output is drained 50 ms at a time and written with a timestamp on every line.
        let capture = Pipe()
        process.standardOutput = output ?? capture
        process.standardError = capture
        process.standardInput = FileHandle.nullDevice
        try process.run()
        try? capture.fileHandleForWriting.close()
        let reader = capture.fileHandleForReading
        defer { try? reader.close() }
        let descriptor = reader.fileDescriptor
        _ = fcntl(descriptor, F_SETFL, fcntl(descriptor, F_GETFL) | O_NONBLOCK)
        var stream = EngineInstallLogStream(log: log)
        defer { stream.flush() }
        let deadline = ContinuousClock.now.advanced(by: timeout)
        do {
            while process.isRunning, ContinuousClock.now < deadline {
                _ = drainInstallOutput(
                    descriptor, into: &stream, deadline: deadline, isCancelled: Task.isCancelled)
                try Task.checkCancellation()
                try await Task.sleep(for: .milliseconds(50))
            }
        } catch {
            let tail = ContinuousClock.now.advanced(by: .seconds(1))
            _ = drainInstallOutput(descriptor, into: &stream, deadline: tail, isCancelled: false)
            if process.isRunning { process.terminate() }
            throw error
        }
        let finalDeadline = ContinuousClock.now.advanced(by: .seconds(1))
        guard !process.isRunning else {
            _ = drainInstallOutput(descriptor, into: &stream, deadline: finalDeadline, isCancelled: false)
            process.terminate()
            throw EngineInstallFailure.timedOut
        }
        while drainInstallOutput(descriptor, into: &stream, deadline: finalDeadline, isCancelled: false)
            == .budgetReached {}
        return process.terminationStatus
    }

    private nonisolated func drainInstallOutput(
        _ descriptor: Int32, into stream: inout EngineInstallLogStream,
        deadline: ContinuousClock.Instant, isCancelled: Bool
    ) -> EngineInstallDrainOutcome {
        var bytes = [UInt8](repeating: 0, count: 4096)
        let result = drainEngineInstallOutput(
            isCancelled: { isCancelled },
            isPastDeadline: { ContinuousClock.now >= deadline },
            read: { size in
                while true {
                    let count = Darwin.read(descriptor, &bytes, min(size, bytes.count))
                    if count > 0 { return .bytes(Data(bytes[0..<count])) }
                    if count == 0 { return .eof }
                    if errno == EINTR { continue }
                    if errno == EAGAIN || errno == EWOULDBLOCK { return .wouldBlock }
                    return .failure
                }
            }
        )
        for chunk in result.chunks { stream.consume(chunk) }
        return result.outcome
    }
}

/// Turns process chunks into lines; each completed line gets the shared ISO timestamp.
private nonisolated struct EngineInstallLogStream {
    let log: FileHandle
    private var buffer = EngineInstallLogLineBuffer()

    mutating func consume(_ chunk: Data) {
        for line in buffer.consume(chunk) { writeEngineInstallLog(line, to: log) }
    }

    mutating func flush() {
        for line in buffer.flush() { writeEngineInstallLog(line, to: log) }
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
