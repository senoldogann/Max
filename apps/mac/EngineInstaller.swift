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
        let pruneRoot = home.appendingPathComponent("Library/Application Support/Max")
        let pruned = pruneEngineInstallArtifacts(
            root: layout.root, expectedRoot: pruneRoot, now: Date()
        ) { message in
            Logger(subsystem: "dev.senoldogan.max", category: "engine")
                .error("Engine prune: \(message, privacy: .private)")
        }
        if pruned.changed || pruned.incomplete || pruned.failures > 0,
           let pruneLog = try? openEngineInstallLog(near: logURL) {
            defer { try? pruneLog.close() }
            writeEngineInstallLog(engineInstallPruneMessage(pruned), to: pruneLog)
        }
        // One phase from the durable files, before any install decision:
        // the tree in place may already be the previous one.
        let installStarted = Date()
        let previousBuild = layout.build
        let phase = try readPhase(bundled: build, retry: retry, started: installStarted, from: previousBuild)
        switch phase {
        case .rollingBack:
            return try await finishRollback(
                from: previousBuild, to: build, started: installStarted,
                report: report, register: register
            )
        case .current:
            _ = await register()
            return .ready
        case .previouslyFailed:
            throw EngineInstallFailure.previousFailure
        case .verifying, .schemaRefused, .installNeeded:
            break
        }
        let log = try openEngineInstallLog(near: logURL)
        defer { try? log.close() }
        var installOutcome = "failed"
        defer {
            writeEngineInstallLog(
                engineInstallSummaryMessage(
                    from: previousBuild, to: build,
                    milliseconds: max(0, Int(Date().timeIntervalSince(installStarted) * 1000)),
                    outcome: installOutcome
                ),
                to: log
            )
        }
        if case .verifying = phase {
            guard await register() == .enabled else {
                installOutcome = "awaiting_approval"
                return .awaitingApproval
            }
            await report(.starting)
            do { try await verifyOrRollBack(gate: nil, log: log) }
            catch { installOutcome = installSummaryOutcome(for: error); throw error }
            if layout.build == build {
                installOutcome = "ready"
                return .ready
            }
            if !retry && layout.failedBuild == build {
                throw EngineInstallFailure.previousFailure
            }
        }
        // A bundle refused before is re-checked against the database without preparing it again.
        var refusal: EngineSchemaRefusal?
        if case .schemaRefused(let recorded) = phase {
            refusal = recorded
        } else if case .verifying = phase, layout.schemaRefusal?.build == build {
            refusal = layout.schemaRefusal
        }
        if let refusal {
            do { _ = try guardSchema(build: build, engine: refusal.schema, log: log) }
            catch { installOutcome = installSummaryOutcome(for: error); throw error }
        }

        await report(.preparing)
        let gate: Int32
        do { gate = try await prepareAndActivate(build: build, log: log) }
        catch { installOutcome = installSummaryOutcome(for: error); throw error }
        guard await register() == .enabled else {
            close(gate)
            installOutcome = "awaiting_approval"
            return .awaitingApproval
        }
        await report(.starting)
        do { try await verifyOrRollBack(gate: gate, log: log) }
        catch { installOutcome = installSummaryOutcome(for: error); throw error }
        installOutcome = "ready"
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
        _ = markEngineInstallCacheUsed(root: layout.root, now: Date())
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
                let backup = try EngineDatabaseBackup(root: layout.root).save(oldVersion: layout.build, now: Date())
                if let backup { try layout.recordDatabaseBackup(backup, in: stage) }
                if layout.failedBuild == build { try layout.clearFailedBuild() }
                try layout.writeInstallMarker(EngineInstallMarker(
                    build: build, databaseVersion: databaseVersion, databaseBackup: backup?.lastPathComponent,
                    rollingBack: false, databaseWasAbsent: databaseVersion == nil
                ))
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
        try await rollBack(log: log, failedBuild: installed)
    }

    /// A rollback cut off at an earlier launch: awaiting approval or a failure.
    private func finishRollback(
        from previousBuild: String?, to build: String, started: Date,
        report: @Sendable (EngineInstallStage) async -> Void, register: @Sendable () async -> AgentStatus
    ) async throws -> EngineInstallStage {
        let log = try openEngineInstallLog(near: logURL)
        defer { try? log.close() }
        var installOutcome = "failed"
        defer {
            writeEngineInstallLog(
                engineInstallSummaryMessage(
                    from: previousBuild, to: build,
                    milliseconds: max(0, Int(Date().timeIntervalSince(started) * 1000)),
                    outcome: installOutcome
                ),
                to: log
            )
        }
        guard await register() == .enabled else {
            installOutcome = "awaiting_approval"
            return .awaitingApproval
        }
        await report(.starting)
        do { try await rollBack(log: log) }
        catch {
            installOutcome = installSummaryOutcome(for: error)
            throw error
        }
    }

    /// The outcome token in the one install summary line (task 838).
    private func installSummaryOutcome(for error: Error) -> String {
        switch error as? EngineInstallFailure {
        case .olderThanDatabase:
            return "refused"
        case .rolledBack:
            return "rolled_back"
        default:
            return "failed"
        }
    }

    /// Finishes rollback, releasing the lease before checking the previous engine.
    private func rollBack(log: FileHandle, failedBuild: String? = nil) async throws -> Never {
        let rollback = EngineRollback(layout: layout)
        let backup = rollback.existingBackup(starting: failedBuild)
        let outcome: EngineRollbackOutcome
        do {
            outcome = try await stopAndRestore(failedBuild: failedBuild, log: log)
        } catch EngineLayoutError.busy {
            throw EngineInstallFailure.busy
        } catch EngineInstallFailure.busy {
            throw EngineInstallFailure.busy
        } catch {
            let persisted = (try? layout.readInstallMarker())?.rollingBack == true
            let status = persisted
                ? "The rollback marker remains; next launch can resume."
                : "No rolling-back marker is recorded; the next launch will recheck the install."
            writeEngineInstallLog("Rollback stopped (\(error)). \(status)", to: log)
            if let reason = error as? EngineRollbackError, reason != .noRollback {
                throw EngineInstallFailure.recoveryBlocked(reason, backup: backup, engineStopped: !layout.hasEngineTree)
            }
            if error as? EngineLayoutError == .invalidBackup {
                throw EngineInstallFailure.recoveryFilesUnavailable(backup: backup, engineStopped: !layout.hasEngineTree)
            }
            throw EngineInstallFailure.rollbackFailed(backup, resumable: persisted)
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

    /// The phase the durable files describe. A marker left by a killed installer belongs to the
    /// pending tree `install` verifies next, records a rollback to finish, or is stale. An
    /// unreadable one is kept and fails every attempt, Try again included — as a blocked
    /// recovery, so the owner is offered the folder it sits in.
    private func readPhase(
        bundled: String, retry: Bool, started: Date, from previousBuild: String?
    ) throws -> EngineInstallPhase {
        let marker: EngineInstallMarker?
        do {
            marker = try layout.readInstallMarker()
        } catch {
            if let log = try? openEngineInstallLog(near: logURL) {
                defer { try? log.close() }
                writeEngineInstallLog("Install stopped: the unreadable marker was kept (\(error)).", to: log)
                writeEngineInstallLog(
                    engineInstallSummaryMessage(
                        from: previousBuild, to: bundled,
                        milliseconds: max(0, Int(Date().timeIntervalSince(started) * 1000)),
                        outcome: "failed"
                    ),
                    to: log
                )
            }
            throw EngineInstallFailure.recoveryBlocked(.invalidMarker, backup: nil, engineStopped: false)
        }
        // A stale marker is inert; the next leased install overwrites it.
        // Never change a marker while deciding whether the daemon is busy.
        return engineInstallPhase(
            EngineInstallSnapshot(
                marker: marker, installedBuild: layout.build, treePending: layout.isPending,
                hasExecutable: layout.hasExecutable, failedBuild: layout.failedBuild,
                schemaRefusal: layout.schemaRefusal
            ),
            bundledBuild: bundled, retry: retry
        )
    }

    /// After a verdict; a marker that stays behind is ignored as stale at the next launch.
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

    private func stopAndRestore(failedBuild: String?, log: FileHandle) async throws -> EngineRollbackOutcome {
        let gate = try await holdGate()
        defer { close(gate) }
        let running = try await stopAndLockEngine(log: log)
        defer { close(running) }
        return try EngineRollback(layout: layout).run(starting: failedBuild, now: Date()) {
            writeEngineInstallLog($0, to: log)
        }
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

    private func posixFailure() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
}
