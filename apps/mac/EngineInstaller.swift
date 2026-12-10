import Darwin
import Foundation
import MaxKit
import OSLog

enum EngineInstallStage: Equatable, Sendable {
    case idle
    case preparing
    case starting
    case awaitingApproval
    case ready
    case development
    case failed(String)
}

actor EngineInstaller {
    private let layout: EngineInstallLayout
    private let home: URL
    private let resources: URL?
    private let uv: URL
    private let version: String?
    private let logURL: URL
    private let process = EngineInstallProcess()

    init(home: URL, resources: URL?, bundle: URL, version: String?) {
        self.home = home
        self.layout = EngineInstallLayout(root: home.appendingPathComponent("Library/Application Support/Max"))
        self.resources = resources
        self.uv = bundle.appendingPathComponent("Contents/Helpers/uv")
        self.version = version
        self.logURL = home.appendingPathComponent("Library/Logs/Max/agent.log")
    }

    /// The app's sole updater runs under its own lock. The launcher lock also
    /// spans maxd's lifetime, so KeepAlive cannot race a tree exchange.
    func install(
        report: @Sendable (EngineInstallStage) async -> Void,
        register: @Sendable () async -> AgentStatus
    ) async throws -> EngineInstallStage {
        if layout.isDevelopment {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .info("Using the development engine symlink; not installing.")
            _ = await register()
            return .development
        }
        guard let version, !version.isEmpty else { throw EngineInstallFailure.unavailableBundle }
        try FileManager.default.createDirectory(
            at: layout.root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )
        let lock = try openLock(".engine-install.lock")
        defer { close(lock) }
        guard flock(lock, LOCK_EX | LOCK_NB) == 0 else { throw EngineInstallFailure.busy }

        if !layout.isPending && layout.version == version && layout.hasExecutable {
            _ = await register()
            return .ready
        }
        let log = try installLog()
        defer { try? log.close() }
        if layout.isPending {
            guard await register() == .enabled else { return .awaitingApproval }
            await report(.starting)
            try await verifyOrRollBack(log: log)
            if layout.version == version { return .ready }
        }

        await report(.preparing)
        try await prepareAndActivate(version: version, log: log)
        guard await register() == .enabled else { return .awaitingApproval }
        await report(.starting)
        try await verifyOrRollBack(log: log)
        return .ready
    }

    private func prepareAndActivate(version: String, log: FileHandle) async throws {
        guard let source = resources?.appendingPathComponent("engine"),
              FileManager.default.isExecutableFile(atPath: uv.path)
        else { throw EngineInstallFailure.unavailableBundle }

        // If the app is killed while uv is working, a new attempt never reuses
        // or races that process's directory.
        let stage = layout.root.appendingPathComponent(".engine-prepare-" + UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: stage) }
        try removeAbandonedStages()
        try FileManager.default.copyItem(at: source, to: stage)
        let python = try String(contentsOf: stage.appendingPathComponent(".python-version"), encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let environment = processEnvironment()
        let venv = try await process.run(
            uv, ["venv", "--relocatable", "--managed-python", "--python", python, "--no-config"],
            directory: stage, environment: environment, log: log, timeout: .seconds(300)
        )
        guard venv == 0 else { throw EngineInstallFailure.prepare }
        let sync = try await process.run(
            uv, ["sync", "--frozen", "--no-editable", "--no-dev", "--managed-python", "--python", python, "--no-config"],
            directory: stage, environment: environment, log: log, timeout: .seconds(300)
        )
        guard sync == 0 else { throw EngineInstallFailure.prepare }
        try layout.prepare(stage, version: version)
        let lock = try await stopAndLockEngine(log: log)
        defer { close(lock) }
        let backups = EngineDatabaseBackup(root: layout.root)
        if let backup = try backups.save(oldVersion: layout.version, now: Date()) {
            try layout.recordDatabaseBackup(backup, in: stage)
        }
        try layout.activate(stage)
    }

    private func verifyOrRollBack(log: FileHandle) async throws {
        try layout.recoverBackup()
        guard let installed = layout.version else { throw EngineInstallFailure.unavailableBundle }
        if (try? await launchctl(["kickstart", "-k", job], log: log)) == 0,
           await engineIsHealthy(version: installed, currentAPI: true)
        {
            try layout.finish()
            return
        }
        let databaseBackup = layout.databaseBackup
        let restored: Bool
        do {
            let lock = try await stopAndLockEngine(log: log)
            defer { close(lock) }
            restored = try layout.rollback()
        } catch {
            throw EngineInstallFailure.rollbackFailed(databaseBackup)
        }
        if restored {
            guard (try? await launchctl(["kickstart", "-k", job], log: log)) == 0,
                  await engineIsHealthy(version: layout.version, currentAPI: false)
            else {
                throw EngineInstallFailure.rollbackFailed(databaseBackup)
            }
            throw EngineInstallFailure.rolledBack(databaseBackup)
        }
        throw EngineInstallFailure.firstInstallFailed(databaseBackup)
    }

    private func stopAndLockEngine(log: FileHandle) async throws -> Int32 {
        let lock = try openLock(".engine-running.lock")
        do {
            if flock(lock, LOCK_EX | LOCK_NB) == 0 { return lock }
            guard errno == EWOULDBLOCK else { throw posixFailure() }
            _ = try await launchctl(["kill", "SIGTERM", job], log: log)
            let deadline = ContinuousClock.now.advanced(by: .seconds(10))
            while ContinuousClock.now < deadline {
                if flock(lock, LOCK_EX | LOCK_NB) == 0 { return lock }
                guard errno == EWOULDBLOCK else { throw posixFailure() }
                try await Task.sleep(for: .milliseconds(50))
            }
            throw EngineInstallFailure.busy
        } catch {
            close(lock)
            throw error
        }
    }

    private func engineIsHealthy(version: String?, currentAPI: Bool) async -> Bool {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 1
        config.timeoutIntervalForResource = 1
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let deadline = ContinuousClock.now.advanced(by: .seconds(30))
        while ContinuousClock.now.advanced(by: .seconds(2)) <= deadline, !Task.isCancelled {
            if let client = try? localClient(session: session),
               let health = try? await client.health(), health.status == "ok",
               let info = try? await client.serverInfo(), version == nil || info.engineVersion == version,
               !currentAPI || info.apiVersion == ClientVersion.current.apiVersion
            {
                return true
            }
            try? await Task.sleep(for: .milliseconds(250))
        }
        return false
    }

    private func localClient(session: URLSession) throws -> MaxClient {
        guard let url = URL(string: "http://127.0.0.1:8770") else { preconditionFailure("invalid loopback URL") }
        let token = try LocalDeviceToken.read(dataDirectory: layout.root)
        return MaxClient(baseURL: url, deviceToken: token, session: session)
    }

    private var job: String { "gui/\(getuid())/dev.senoldogan.max.agent" }

    private func launchctl(_ arguments: [String], log: FileHandle) async throws -> Int32 {
        try await process.run(
            URL(fileURLWithPath: "/bin/launchctl"), arguments, directory: layout.root,
            environment: processEnvironment(), log: log, timeout: .seconds(10)
        )
    }

    private func openLock(_ name: String) throws -> Int32 {
        let descriptor = open(layout.root.appendingPathComponent(name).path, O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_RDWR, 0o600)
        guard descriptor >= 0 else { throw posixFailure() }
        return descriptor
    }

    private func installLog() throws -> FileHandle {
        let directory = logURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )
        let path = directory.appendingPathComponent("engine-install.log").path
        let descriptor = open(path, O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_WRONLY | O_TRUNC, 0o600)
        guard descriptor >= 0 else { throw posixFailure() }
        return FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
    }

    private func processEnvironment() -> [String: String] {
        [
            "HOME": home.path,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "UV_CACHE_DIR": layout.root.appendingPathComponent("uv-cache").path,
            "UV_PYTHON_INSTALL_DIR": layout.root.appendingPathComponent("python").path,
            "UV_PYTHON_PREFERENCE": "only-managed",
        ]
    }

    private func removeAbandonedStages() throws {
        let cutoff = Date().addingTimeInterval(-86_400)
        let files = try FileManager.default.contentsOfDirectory(
            at: layout.root, includingPropertiesForKeys: [.contentModificationDateKey]
        )
        for file in files where isAbandonedStageName(file.lastPathComponent) {
            if let modified = try file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate,
               modified < cutoff
            {
                try FileManager.default.removeItem(at: file)
            }
        }
    }

    private func isAbandonedStageName(_ name: String) -> Bool {
        for prefix in [".engine-prepare-", ".max-db-backup-"] where name.hasPrefix(prefix) {
            return UUID(uuidString: String(name.dropFirst(prefix.count))) != nil
        }
        return false
    }

    private func posixFailure() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}
