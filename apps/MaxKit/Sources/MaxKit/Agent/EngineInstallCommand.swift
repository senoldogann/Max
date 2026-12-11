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

    public static func environment(home: URL, root: URL) -> [String: String] {
        [
            "HOME": home.path,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "UV_CACHE_DIR": root.appendingPathComponent("uv-cache").path,
            "UV_PYTHON_INSTALL_DIR": root.appendingPathComponent("python").path,
        ]
    }
}
