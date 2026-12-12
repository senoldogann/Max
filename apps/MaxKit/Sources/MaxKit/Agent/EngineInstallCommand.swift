import Foundation

/// Shared with the packaged-install smoke, so it tests the real uv invocation.
public enum EngineInstallCommand {
    public static func venv(python: String) -> [String] {
        ["venv", "--relocatable", "--managed-python", "--python", python, "--no-config"]
    }

    /// `--compile-bytecode` writes the `.pyc` files while the old engine still
    /// runs. Without it the first start of a new engine compiles every module
    /// at the agent's low priority and outlasts the installer's 30 s health check.
    public static func sync(python: String) -> [String] {
        [
            "sync", "--frozen", "--no-editable", "--no-dev", "--compile-bytecode", "--managed-python",
            "--python", python, "--no-config",
        ]
    }

    /// The entry point of the engine tree at `engine`, staged or installed.
    public static func maxd(in engine: URL) -> URL {
        engine.appendingPathComponent(".venv/bin/maxd")
    }

    /// Prints the store schema the engine migrates to and exits; reads no settings or data.
    public static let schemaVersion = ["--schema-version"]

    public static func environment(home: URL, root: URL) -> [String: String] {
        [
            "HOME": home.path,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "UV_CACHE_DIR": root.appendingPathComponent("uv-cache").path,
            "UV_PYTHON_INSTALL_DIR": root.appendingPathComponent("python").path,
        ]
    }
}
