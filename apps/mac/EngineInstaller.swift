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
        // Before any install decision: the tree in place may already be the previous one.
        if try discardStaleInstallMarker().finishRollback {
            return try await finishRollback(report: report, register: register)
        }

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
        // A bundle refused before is re-checked against the database without preparing it again.
        if let refusal = layout.schemaRefusal, refusal.build == build {
            _ = try guardSchema(build: build, engine: refusal.schema, log: log)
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
        // Checked while the running engine is untouched: an older engine never replaces it.
        let schema = try await bundledSchema(stage: stage, environment: environment, log: log)
        _ = try guardSchema(build: build, engine: schema, log: log)
        try layout.prepare(stage, build: build)
        let gate = try await holdGate()
        do {
            let lock = try await stopAndLockEngine(log: log)
            defer { close(lock) }
            // With maxd stopped the version cannot move; the marker records it for a rollback.
            let databaseVersion = try guardSchema(build: build, engine: schema, log: log)
            let backup = try EngineDatabaseBackup(root: layout.root).save(oldVersion: layout.build, now: Date())
            if let backup { try layout.recordDatabaseBackup(backup, in: stage) }
            if layout.failedBuild == build { try layout.clearFailedBuild() }
            try layout.writeInstallMarker(EngineInstallMarker(
                build: build, databaseVersion: databaseVersion, databaseBackup: backup?.lastPathComponent, rollingBack: false
            ))
            try layout.activate(stage)
            return gate
        } catch {
            // Not switched: KeepAlive restarts the engine that was running once the gate opens.
            // A switched tree keeps its marker for the next launch to verify.
            if !layout.isPending { try? layout.clearInstallMarker() }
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
            clearInstallMarker(log: log)
            return
        }
        do {
            try layout.recordFailedBuild(installed)
        } catch {
            writeEngineInstallLog("Could not save failed-build receipt (\((error as NSError).code)).", to: log)
        }
        // Recorded before anything is undone; the marker and backup stay until the rollback is done.
        do {
            try layout.writeInstallMarker(engineRollbackMarker(
                recorded: try layout.readInstallMarker(), failedBuild: installed, receiptBackup: layout.databaseBackupName
            ))
        } catch {
            writeEngineInstallLog("Rollback not started: could not record it (\(error)).", to: log)
            throw EngineInstallFailure.rollbackFailed(layout.databaseBackup)
        }
        try await rollBack(log: log)
    }

    /// A rollback cut off at an earlier launch: awaiting approval or a failure.
    private func finishRollback(
        report: @Sendable (EngineInstallStage) async -> Void, register: @Sendable () async -> AgentStatus
    ) async throws -> EngineInstallStage {
        let log = try installLog()
        defer { try? log.close() }
        guard await register() == .enabled else { return .awaitingApproval }
        await report(.starting)
        try await rollBack(log: log)
    }

    /// Finishes the rollback (an engine keeps running when only the marker is left); always a failure the owner sees.
    private func rollBack(log: FileHandle) async throws -> Never {
        var backup: URL?
        let outcome: EngineRollbackOutcome
        do {
            backup = try layout.readInstallMarker()?.databaseBackup.flatMap(layout.databaseBackup(named:))
            outcome = try await stopAndRestore(log: log)
        } catch {
            writeEngineInstallLog("Rollback stopped; marker and backup kept, next launch resumes (\(error)).", to: log)
            throw EngineInstallFailure.rollbackFailed(backup)
        }
        let healthy = outcome.previousEngine ? await kickstartAndVerify(build: layout.build, currentAPI: false, log: log) : false
        throw EngineInstallFailure(engineRollbackVerdict(previousEngine: outcome.previousEngine, previousEngineHealthy: healthy), backup: backup)
    }

    /// Runs `maxd --schema-version` in the staged venv: the count comes from the code that would run.
    private func bundledSchema(stage: URL, environment: [String: String], log: FileHandle) async throws -> Int {
        let output = Pipe()
        let status = try await process.run(
            EngineInstallCommand.maxd(in: stage), EngineInstallCommand.schemaVersion,
            directory: stage, environment: environment, log: log, timeout: .seconds(60), output: output
        )
        let reply = String(decoding: output.fileHandleForReading.readDataToEndOfFile().prefix(64), as: UTF8.self)
        guard status == 0, let schema = parseEngineSchemaVersion(reply) else {
            writeEngineInstallLog("Install stopped: the bundled engine did not report its schema (exit \(status)).", to: log)
            throw EngineInstallFailure.prepare
        }
        return schema
    }

    /// Refuses a bundled engine older than the database and remembers the refusal for this
    /// build; returns the database version. An unreadable database also stops the install.
    private func guardSchema(build: String, engine: Int, log: FileHandle) throws -> Int? {
        let stored: Int?
        do {
            stored = try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: layout.root))
        } catch {
            writeEngineInstallLog("Install refused: could not read the database schema (\(error)).", to: log)
            throw EngineInstallFailure.databaseUnreadable
        }
        switch engineSchemaDecision(bundled: engine, stored: stored) {
        case .allowed:
            if layout.schemaRefusal != nil { try layout.clearSchemaRefusal() }
            return stored
        case .refused(let engine, let database):
            writeEngineInstallLog(engineSchemaRefusalLine(engine: engine, database: database), to: log)
            do {
                try layout.recordSchemaRefusal(EngineSchemaRefusal(build: build, schema: engine))
            } catch {
                writeEngineInstallLog("Could not save the refusal receipt (\((error as NSError).code)).", to: log)
            }
            throw EngineInstallFailure.olderThanDatabase
        }
    }

    /// A marker left by a killed installer belongs to the pending tree `install` verifies next, records a
    /// rollback to finish, or is stale. An unreadable one is kept and fails every attempt, Try again included.
    private func discardStaleInstallMarker() throws -> EngineResumePlan {
        let marker: EngineInstallMarker?
        do {
            marker = try layout.readInstallMarker()
        } catch {
            writeEngineInstallLog("Install stopped: the install marker cannot be read; it is kept (\(error)).", to: try installLog())
            throw EngineInstallFailure.rollbackFailed(layout.databaseBackup)
        }
        let plan = engineResumePlan(marker: marker, installedBuild: layout.build, treePending: layout.isPending)
        if plan.discardMarker { try layout.clearInstallMarker() }
        return plan
    }

    /// After a verdict; a marker that stays behind is discarded as stale at the next launch.
    private func clearInstallMarker(log: FileHandle) {
        do {
            try layout.clearInstallMarker()
        } catch {
            writeEngineInstallLog("Could not remove the install marker (\((error as NSError).code)).", to: log)
        }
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
                writeEngineInstallLog("Health not checked: launchctl kickstart returned \(status).", to: log)
                return false
            }
        } catch {
            writeEngineInstallLog("Health not checked: could not kickstart (\((error as NSError).code)).", to: log)
            return false
        }
        return await EngineHealthCheck(root: layout.root).verify(build: build, currentAPI: currentAPI, log: log)
    }

    private func stopAndRestore(log: FileHandle) async throws -> EngineRollbackOutcome {
        let rollback = EngineRollback(layout: layout)
        if let settled = try rollback.settle(log: { writeEngineInstallLog($0, to: log) }) { return settled }
        let gate = try await holdGate()
        defer { close(gate) }
        let lock = try await stopAndLockEngine(log: log)
        defer { close(lock) }
        return try rollback.run(now: Date()) { writeEngineInstallLog($0, to: log) }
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
        for prefix in [".engine-prepare-", ".engine-discard-", ".max-db-backup-", ".max-db-restore-"] where name.hasPrefix(prefix) {
            return UUID(uuidString: String(name.dropFirst(prefix.count))) != nil
        }
        return false
    }

    private func posixFailure() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}
