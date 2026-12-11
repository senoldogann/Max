import Foundation
import XCTest
@testable import MaxKit

final class EngineInstallCommandTests: XCTestCase {
    func testCommandsUseOneManagedPythonSelectorAndFrozenDependencies() {
        let version = "3.13.11"
        XCTAssertEqual(
            EngineInstallCommand.venv(python: version),
            ["venv", "--relocatable", "--managed-python", "--python", version, "--no-config"]
        )
        XCTAssertEqual(
            EngineInstallCommand.sync(python: version),
            ["sync", "--frozen", "--no-editable", "--no-dev", "--compile-bytecode", "--managed-python", "--python", version, "--no-config"]
        )
    }

    func testChildEnvironmentDoesNotSupplyConflictingUvPreferenceOrOwnerConfiguration() {
        let home = URL(fileURLWithPath: "/test-home")
        let root = home.appendingPathComponent("Library/Application Support/Max")
        XCTAssertEqual(EngineInstallCommand.environment(home: home, root: root), [
            "HOME": home.path,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "UV_CACHE_DIR": root.appendingPathComponent("uv-cache").path,
            "UV_PYTHON_INSTALL_DIR": root.appendingPathComponent("python").path,
        ])
    }
}
