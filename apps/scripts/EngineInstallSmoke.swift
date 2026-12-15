// Compiled with the MaxKit Agent files install-smoke-lib.sh lists; not part of Max.app. It
// makes the updater's install decision, runs its uv commands and schema guard, backs the
// database up, writes the install marker and switches the tree, but never launchctl, so the
// owner's agent is not touched. An installed tree stays pending until the caller runs the
// finish form after its health verdict, the app's order (task 364); after a failed verdict
// the caller runs the rollback form instead, the app's EngineRollback with the engine
// already stopped by the caller (task 394).
import Darwin
import Foundation

@main
struct EngineInstallSmoke {
    static func main() throws {
        let arguments = CommandLine.arguments
        if arguments.count == 3, arguments[1] == "finish" {
            let layout = EngineInstallLayout(root: URL(fileURLWithPath: arguments[2]))
            try layout.finish()
            try layout.clearInstallMarker()
            print("finished")
            return
        }
        if arguments.count == 4, arguments[1] == "rollback" {
            let layout = EngineInstallLayout(root: URL(fileURLWithPath: arguments[2]))
            let outcome = try EngineRollback(layout: layout).run(starting: arguments[3], now: Date()) {
                FileHandle.standardError.write(Data(($0 + "\n").utf8))
            }
            let replaced = outcome.replacedDatabase?.lastPathComponent ?? "none"
            print("rolled-back \(outcome.previousEngine) \(replaced)")
            return
        }
        precondition(arguments.count == 5, "usage: smoke <uv> <bundled engine> <home> <data root>")
        let uv = URL(fileURLWithPath: arguments[1])
        let source = URL(fileURLWithPath: arguments[2])
        let home = URL(fileURLWithPath: arguments[3])
        let layout = EngineInstallLayout(root: URL(fileURLWithPath: arguments[4]))
        let build = try EngineBuild.read(engine: source)
        let decision = engineInstallDecision(
            installed: layout.build, bundled: build, pending: layout.isPending, hasExecutable: layout.hasExecutable
        )
        guard decision == .install else {
            print("current \(build)")
            return
        }
        let stage = layout.root.appendingPathComponent(".engine-prepare-" + UUID().uuidString)
        try FileManager.default.copyItem(at: source, to: stage)
        let python = try String(contentsOf: stage.appendingPathComponent(".python-version"), encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let environment = EngineInstallCommand.environment(home: home, root: layout.root)
        for command in [EngineInstallCommand.venv(python: python), EngineInstallCommand.sync(python: python)] {
            _ = try run(uv, command, in: stage, environment: environment)
        }
        let reply = try run(
            EngineInstallCommand.maxd(in: stage), EngineInstallCommand.schemaVersion, in: stage, environment: environment
        )
        guard let schema = parseEngineSchemaVersion(reply) else { exit(2) }
        let stored = try EngineDatabaseSchema.read(database: EngineDatabaseSchema.store(in: layout.root))
        if case .refused(let engine, let database) = engineSchemaDecision(bundled: schema, stored: stored) {
            try FileManager.default.removeItem(at: stage)
            print("refused \(build) \(engine) \(database)")
            return
        }
        try layout.prepare(stage, build: build)
        // The app's order with the engine stopped: database backup and
        // its receipt, the install marker, then the switch. The tree
        // stays pending until the caller's health verdict and finish.
        try layout.activate(stage) {
            let backup = try EngineDatabaseBackup(root: layout.root).save(oldVersion: layout.build, now: Date())
            if let backup { try layout.recordDatabaseBackup(backup, in: stage) }
            try layout.writeInstallMarker(EngineInstallMarker(
                build: build, databaseVersion: stored, databaseBackup: backup?.lastPathComponent,
                rollingBack: false, databaseWasAbsent: stored == nil
            ))
        }
        print("installed \(build)")
    }

    /// Runs a command to completion and returns its standard output; a failure ends the smoke.
    private static func run(
        _ executable: URL, _ arguments: [String], in directory: URL, environment: [String: String]
    ) throws -> String {
        let process = Process()
        let output = Pipe()
        process.executableURL = executable
        process.currentDirectoryURL = directory
        process.arguments = arguments
        process.environment = environment
        process.standardOutput = output
        try process.run()
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { exit(process.terminationStatus) }
        return String(decoding: data, as: UTF8.self)
    }
}
