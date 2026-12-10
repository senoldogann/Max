// Compiled with EngineInstallCommand.swift by install-smoke.sh; not part of Max.app.
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif
import Foundation

@main
struct EngineInstallSmoke {
    static func main() throws {
        let arguments = CommandLine.arguments
        precondition(arguments.count == 6)
        let uv = URL(fileURLWithPath: arguments[1])
        let stage = URL(fileURLWithPath: arguments[2])
        let home = URL(fileURLWithPath: arguments[3])
        let root = URL(fileURLWithPath: arguments[4])
        let version = arguments[5]
        for command in [EngineInstallCommand.venv(python: version), EngineInstallCommand.sync(python: version)] {
            let process = Process()
            process.executableURL = uv
            process.currentDirectoryURL = stage
            process.arguments = command
            process.environment = EngineInstallCommand.environment(home: home, root: root)
            try process.run()
            process.waitUntilExit()
            guard process.terminationStatus == 0 else {
                exit(process.terminationStatus)
            }
        }
    }
}
