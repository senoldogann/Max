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
        try discardStaleInstallMarker()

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
        try layout.removeAbandonedStages()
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
        var wroteMarker = false
        do {
            let running = try await stopAndLockEngine(log: log)
            defer { close(running) }
            try layout.activate(stage) {
                // Both the launcher and daemon are fenced; the version
                // recorded here cannot advance during the backup and swap.
                let databaseVersion = try guardSchema(build: build, engine: schema, log: log)
                let backups = EngineDatabaseBackup(root: layout.root)
                if let backup = try backups.save(oldVersion: layout.build, now: Date()) {
                    try layout.recordDatabaseBackup(backup, in: stage)
                }
                if layout.failedBuild == build { try layout.clearFailedBuild() }
                try layout.writeInstallMarker(EngineInstallMarker(build: build, databaseVersion: databaseVersion))
                wroteMarker = true
            }
            return gate
        } catch {
            // A busy daemon did not enter the transition or write a marker.
            // A switched tree keeps its marker for the next launch to verify.
            if wroteMarker && !layout.isPending { try? layout.clearInstallMarker() }
            close(gate)
            if error as? EngineLayoutError == .busy { throw EngineInstallFailure.busy }
            throw error
        }
    }

    private func verifyOrRollBack(gate: Int32?, log: FileHandle) async throws {
        var heldGate = gate
        defer { if let heldGate { close(heldGate) } }
        if heldGate == nil {
            // Resuming an interrupted switch can move engine.new to the
            // backup path. Fence it before trying to start the pending tree.
            heldGate = try await holdGate()
            let running = try await stopAndLockEngine(log: log)
            defer { close(running) }
            do {
                try layout.recoverBackup()
            } catch EngineLayoutError.busy {
                throw EngineInstallFailure.busy
            }
        }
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
        let databaseBackup = layout.databaseBackup
        let marker = layout.installMarker.flatMap { $0.build == installed ? $0 : nil }
        let restored: Bool
        do {
            restored = try await stopAndRestore(
                failedBuild: installed, marker: marker, databaseBackup: databaseBackup, log: log
            )
        } catch EngineLayoutError.busy {
            throw EngineInstallFailure.busy
        } catch EngineInstallFailure.busy {
            throw EngineInstallFailure.busy
        } catch {
            throw EngineInstallFailure.rollbackFailed(databaseBackup)
        }
        clearInstallMarker(log: log)
        if restored {
            guard await kickstartAndVerify(build: layout.build, currentAPI: false, log: log)
            else { throw EngineInstallFailure.rollbackFailed(databaseBackup) }
            throw EngineInstallFailure.rolledBack(databaseBackup)
        }
        throw EngineInstallFailure.firstInstallFailed(databaseBackup)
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

    /// With MaxAgent stopped and the previous tree back: if the failed engine migrated the
    /// database, the previous one would refuse it at every start, so its backup goes back.
    private func restoreDatabaseIfMigrated(marker: EngineInstallMarker?, backup: URL?, log: FileHandle) {
        let live = try? EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: layout.root))
        let hasBackup = backup.map { FileManager.default.fileExists(atPath: $0.path) } ?? false
        guard let backup, let before = marker?.databaseVersion, let migrated = live,
              engineDatabaseRestoreNeeded(live: migrated, beforeActivation: before, hasBackup: hasBackup)
        else { return }
        do {
            let replaced = try EngineDatabaseRestore(root: layout.root).restore(backup: backup, now: Date())
            writeEngineInstallLog(
                "Restored \(backup.lastPathComponent): the failed engine migrated the database from schema \(before) "
                    + "to \(migrated); the replaced database is in \(replaced.lastPathComponent).",
                to: log
            )
        } catch {
            writeEngineInstallLog("Could not restore the database backup (\((error as NSError).code)).", to: log)
        }
    }

    /// A marker left by a killed installer either belongs to the pending tree that
    /// `install` verifies next (which reads it again) or is stale.
    private func discardStaleInstallMarker() throws {
        let plan = engineResumePlan(
            markerPresent: layout.hasInstallMarker, marker: layout.installMarker,
            installedBuild: layout.build, treePending: layout.isPending
        )
        if plan.discardMarker { try layout.clearInstallMarker() }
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

    private func stopAndRestore(
        failedBuild: String, marker: EngineInstallMarker?, databaseBackup: URL?, log: FileHandle
    ) async throws -> Bool {
        let gate = try await holdGate()
        defer { close(gate) }
        let running = try await stopAndLockEngine(log: log)
        defer { close(running) }
        return try layout.rollback(
            beforeRollback: {
                do {
                    try layout.recordFailedBuild(failedBuild)
                } catch {
                    writeEngineInstallLog(
                        "Could not save failed-build receipt (\((error as NSError).code)).", to: log
                    )
                }
            },
            restoreDatabase: {
                restoreDatabaseIfMigrated(marker: marker, backup: databaseBackup, log: log)
            }
        )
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

    private func posixFailure() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}
