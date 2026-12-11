import Darwin
import Foundation
import MaxKit
import OSLog

actor EngineInstaller {
    private let layout: EngineInstallLayout
    private let home: URL
    private let resources: URL?
    private let uv: URL
    private let logURL: URL
    private let process = EngineInstallProcess()

    init(home: URL, resources: URL?, bundle: URL) {
        self.home = home
        self.layout = EngineInstallLayout(root: home.appendingPathComponent("Library/Application Support/Max"))
        self.resources = resources
        self.uv = bundle.appendingPathComponent("Contents/Helpers/uv")
        self.logURL = home.appendingPathComponent("Library/Logs/Max/agent.log")
    }

    /// The app's sole updater runs under its own lock. The launcher lock also
    /// spans maxd's lifetime, so KeepAlive cannot race a tree exchange.
    func install(
        retry: Bool,
        report: @Sendable (EngineInstallStage) async -> Void,
        register: @Sendable () async -> AgentStatus
    ) async throws -> EngineInstallStage {
        if layout.isDevelopment {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .info("Using the development engine symlink; not installing.")
            _ = await register()
            return .development
        }
        let build = try bundledBuild()
        try FileManager.default.createDirectory(
            at: layout.root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )
        let lock = try openLock(".engine-install.lock")
        defer { close(lock) }
        guard flock(lock, LOCK_EX | LOCK_NB) == 0 else { throw EngineInstallFailure.busy }

        let decision = engineInstallDecision(
            installed: layout.build, bundled: build, pending: layout.isPending, hasExecutable: layout.hasExecutable
        )
        if decision == .current {
            _ = await register()
            return .ready
        }
        if !layout.isPending && !retry && layout.failedBuild == build {
            throw EngineInstallFailure.previousFailure
        }
        let log = try installLog()
        defer { try? log.close() }
        if layout.isPending {
            guard await register() == .enabled else { return .awaitingApproval }
            await report(.starting)
            try await verifyOrRollBack(gate: nil, log: log)
            if layout.build == build { return .ready }
            if !retry && layout.failedBuild == build {
                throw EngineInstallFailure.previousFailure
            }
        }

        await report(.preparing)
        let gate = try await prepareAndActivate(build: build, log: log)
        guard await register() == .enabled else {
            close(gate)
            return .awaitingApproval
        }
        await report(.starting)
        try await verifyOrRollBack(gate: gate, log: log)
        return .ready
    }

    private func bundledBuild() throws -> String {
        guard let engine = resources?.appendingPathComponent("engine") else {
            throw EngineInstallFailure.unavailableBundle
        }
        do {
            return try EngineBuild.read(engine: engine)
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Cannot read the bundled engine build id: \(error.localizedDescription, privacy: .public)")
            throw EngineInstallFailure.unavailableBundle
        }
    }

    private func prepareAndActivate(build: String, log: FileHandle) async throws -> Int32 {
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
        let environment = EngineInstallCommand.environment(home: home, root: layout.root)
        let venv = try await process.run(
            uv, EngineInstallCommand.venv(python: python),
            directory: stage, environment: environment, log: log, timeout: .seconds(300)
        )
        guard venv == 0 else { throw EngineInstallFailure.prepare }
        let sync = try await process.run(
            uv, EngineInstallCommand.sync(python: python),
            directory: stage, environment: environment, log: log, timeout: .seconds(300)
        )
        guard sync == 0 else { throw EngineInstallFailure.prepare }
        try layout.prepare(stage, build: build)
        let gate = try await holdGate()
        do {
            let lock = try await stopAndLockEngine(log: log)
            defer { close(lock) }
            let backups = EngineDatabaseBackup(root: layout.root)
            if let backup = try backups.save(oldVersion: layout.build, now: Date()) {
                try layout.recordDatabaseBackup(backup, in: stage)
            }
            if layout.failedBuild == build { try layout.clearFailedBuild() }
            try layout.activate(stage)
            return gate
        } catch {
            close(gate)
            throw error
        }
    }

    private func verifyOrRollBack(gate: Int32?, log: FileHandle) async throws {
        var heldGate = gate
        defer { if let heldGate { close(heldGate) } }
        try layout.recoverBackup()
        guard let installed = layout.build else { throw EngineInstallFailure.unavailableBundle }
        if let gate = heldGate {
            close(gate)     // Release just before our restart, after the tree is stable.
            heldGate = nil
        }
        if layout.failedBuild != installed,
           await kickstartAndVerify(build: installed, currentAPI: true, log: log)
        {
            try layout.finish()
            return
        }
        let databaseBackup = layout.databaseBackup
        do {
            try layout.recordFailedBuild(installed)
        } catch {
            writeInstallLog("Could not save failed-build receipt (\((error as NSError).code)).", to: log)
        }
        let restored: Bool
        do {
            restored = try await stopAndRestore(log: log)
        } catch {
            throw EngineInstallFailure.rollbackFailed(databaseBackup)
        }
        if restored {
            guard await kickstartAndVerify(build: layout.build, currentAPI: false, log: log)
            else { throw EngineInstallFailure.rollbackFailed(databaseBackup) }
            throw EngineInstallFailure.rolledBack(databaseBackup)
        }
        throw EngineInstallFailure.firstInstallFailed(databaseBackup)
    }

    private func kickstartAndVerify(build: String?, currentAPI: Bool, log: FileHandle) async -> Bool {
        do {
            // A job launchd is throttling (it exited moments ago, e.g. at the gate)
            // makes kickstart wait out ThrottleInterval (10 s) plus the exit
            // timeout; measured at about 20 s on the owner's Mac.
            // No `-k`: the old engine is already stopped under the running lock,
            // so any instance alive now runs the tree being verified. KeepAlive
            // may start it on its own while kickstart waits, and `-k` would then
            // kill that fresh engine and leave the health check facing a
            // throttled job (seen on 2026-12-11: rolled back after 30 s).
            let status = try await launchctl(["kickstart", job], log: log, timeout: .seconds(60))
            guard status == 0 else {
                writeInstallLog("Health not checked: launchctl kickstart returned \(status).", to: log)
                return false
            }
        } catch {
            writeInstallLog("Health not checked: could not kickstart (\((error as NSError).code)).", to: log)
            return false
        }
        return await engineIsHealthy(build: build, currentAPI: currentAPI, log: log)
    }

    private func stopAndRestore(log: FileHandle) async throws -> Bool {
        let gate = try await holdGate()
        defer { close(gate) }
        let lock = try await stopAndLockEngine(log: log)
        defer { close(lock) }
        return try layout.rollback()
    }

    private func holdGate() async throws -> Int32 {
        let gate = try openLock(".engine-gate.lock")
        do {
            let deadline = ContinuousClock.now.advanced(by: .seconds(2))
            while ContinuousClock.now < deadline {
                if flock(gate, LOCK_EX | LOCK_NB) == 0 { return gate }
                guard errno == EWOULDBLOCK else { throw posixFailure() }
                try await Task.sleep(for: .milliseconds(10))
            }
            throw EngineInstallFailure.busy
        } catch {
            close(gate)
            throw error
        }
    }

    private func stopAndLockEngine(log: FileHandle) async throws -> Int32 {
        let lock = try openLock(".engine-running.lock")
        do {
            if flock(lock, LOCK_EX | LOCK_NB) == 0 { return lock }
            guard errno == EWOULDBLOCK else { throw posixFailure() }
            _ = try await launchctl(["kill", "SIGTERM", job], log: log, timeout: .seconds(10))
            // maxd closes Chrome and its live view on the way out; with a browser
            // open that took 10.6 s on the owner's Mac, past the old 10 s wait.
            let deadline = ContinuousClock.now.advanced(by: .seconds(30))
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

    private func engineIsHealthy(build: String?, currentAPI: Bool, log: FileHandle) async -> Bool {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 1
        config.timeoutIntervalForResource = 1
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let deadline = ContinuousClock.now.advanced(by: .seconds(30))
        var lastError = "no health response"
        var observed = "version not reported"
        while ContinuousClock.now.advanced(by: .seconds(2)) <= deadline, !Task.isCancelled {
            var route = "/v1/health"
            do {
                let client = try localClient(session: session)
                let health = try await client.health()
                guard health.status == "ok" else {
                    lastError = "health did not report ok"
                    try await Task.sleep(for: .milliseconds(250))
                    continue
                }
                route = "/v1/version"
                let info = try await client.serverInfo()
                // Log bounded single-line diagnostics without tokens, response bodies or URLs.
                let actual = String(decoding: info.engineVersion.utf8.prefix(80), as: UTF8.self).debugDescription
                let reported = info.engineBuild.map { String(decoding: $0.utf8.prefix(80), as: UTF8.self) }
                observed = "observed version=\(actual) build=\(reported ?? "none") api_version=\(info.apiVersion)"
                let sameEngine = build.map {
                    engineReportMatches(expected: $0, engineVersion: info.engineVersion, engineBuild: info.engineBuild)
                } ?? true
                if sameEngine && (!currentAPI || info.apiVersion == ClientVersion.current.apiVersion) {
                    writeInstallLog("Health ok; \(observed).", to: log)
                    return true
                }
                lastError = "engine build or API version did not match"
            } catch MaxClientError.http(let statusCode, _) {
                lastError = "\(route) returned HTTP \(statusCode)"
            } catch {
                lastError = "\(route) failed (\(type(of: error)), code \((error as NSError).code))"
            }
            try? await Task.sleep(for: .milliseconds(250))
        }
        writeInstallLog("Health failed: \(lastError); \(observed).", to: log)
        return false
    }

    private func writeInstallLog(_ message: String, to log: FileHandle) {
        do {
            try log.write(contentsOf: Data((message + "\n").utf8))
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Could not write engine install verdict: \(error.localizedDescription, privacy: .private)")
        }
    }

    private func localClient(session: URLSession) throws -> MaxClient {
        guard let url = URL(string: "http://127.0.0.1:8770") else { preconditionFailure("invalid loopback URL") }
        let token = try LocalDeviceToken.read(dataDirectory: layout.root)
        return MaxClient(baseURL: url, deviceToken: token, session: session, diagnostics: .shared)
    }

    private var job: String { "gui/\(getuid())/dev.senoldogan.max.agent" }

    private func launchctl(_ arguments: [String], log: FileHandle, timeout: Duration) async throws -> Int32 {
        try await process.run(
            URL(fileURLWithPath: "/bin/launchctl"), arguments, directory: layout.root,
            environment: EngineInstallCommand.environment(home: home, root: layout.root),
            log: log, timeout: timeout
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
        let descriptor = open(path, O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_WRONLY | O_APPEND, 0o600)
        guard descriptor >= 0 else { throw posixFailure() }
        var metadata = stat()
        if fstat(descriptor, &metadata) != 0
            || (metadata.st_size > 1_048_576 && ftruncate(descriptor, 0) != 0)
        {
            let error = posixFailure()
            close(descriptor)
            throw error
        }
        return FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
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
