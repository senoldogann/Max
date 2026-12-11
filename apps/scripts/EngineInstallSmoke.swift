// Compiled with EngineInstallCommand.swift, EngineInstallLayout.swift and EngineBuild.swift by
// install-smoke.sh; not part of Max.app. It makes the updater's install decision and runs its
// uv commands and tree switch, but never launchctl, so the owner's agent is not touched.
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
        for command in [EngineInstallCommand.venv(python: python), EngineInstallCommand.sync(python: python)] {
            let process = Process()
            process.executableURL = uv
            process.currentDirectoryURL = stage
            process.arguments = command
            process.environment = EngineInstallCommand.environment(home: home, root: layout.root)
            try process.run()
            process.waitUntilExit()
            guard process.terminationStatus == 0 else {
                exit(process.terminationStatus)
            }
        }
        try layout.prepare(stage, build: build)
        try layout.activate(stage)
        try layout.finish()
        print("installed \(build)")
    }
}
