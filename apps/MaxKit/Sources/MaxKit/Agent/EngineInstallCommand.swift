import Foundation

/// Shared with the packaged-install smoke, so it tests the real uv invocation.
public enum EngineInstallCommand {
    public static func venv(python: String) -> [String] {
        ["venv", "--relocatable", "--managed-python", "--python", python, "--no-config"]
    }

    public static func sync(python: String) -> [String] {
        ["sync", "--frozen", "--no-editable", "--no-dev", "--managed-python", "--python", python, "--no-config"]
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
