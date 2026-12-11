// Compiled with the MaxKit Agent files install-smoke.sh lists; not part of Max.app. It makes the
// updater's install decision, runs its uv commands and schema guard and switches the tree, but
// never launchctl, so the owner's agent is not touched.
import Darwin
import Foundation

@main
struct EngineInstallSmoke {
    static func main() throws {
        let arguments = CommandLine.arguments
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
        try layout.activate(stage)
        try layout.finish()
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
