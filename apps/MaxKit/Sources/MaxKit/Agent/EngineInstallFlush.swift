#if os(macOS)
import Darwin
import Foundation

func flushEngineFile(_ url: URL) throws {
    try flushEnginePath(url, flags: O_RDWR)
}

func flushEngineDirectory(_ url: URL) throws {
    try flushEnginePath(url, flags: O_RDONLY | O_DIRECTORY)
}

private func flushEnginePath(_ url: URL, flags: Int32) throws {
    let descriptor = open(url.path, flags | O_CLOEXEC | O_NOFOLLOW)
    guard descriptor >= 0 else { throw installFlushError(url, code: errno) }
    defer { close(descriptor) }
    while fcntl(descriptor, F_FULLFSYNC) == -1 {
        let code = errno
        if code != EINTR { throw installFlushError(url, code: code) }
    }
}

private func installFlushError(_ url: URL, code: Int32) -> NSError {
    NSError(domain: NSPOSIXErrorDomain, code: Int(code), userInfo: [
        NSFilePathErrorKey: url.path,
        NSLocalizedDescriptionKey: "Could not flush installer state at \(url.lastPathComponent) (errno \(code))."
    ])
}
#endif
