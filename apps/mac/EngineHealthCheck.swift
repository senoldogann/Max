import Foundation
import MaxKit
import OSLog

/// Loopback health plus the authenticated `GET /v1/version`, polled for up to 30 s after a
/// kickstart. Writes one bounded verdict line to engine-install.log.
nonisolated struct EngineHealthCheck: Sendable {
    let root: URL

    func verify(build: String?, currentAPI: Bool, log: FileHandle) async -> Bool {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 1
        config.timeoutIntervalForResource = 1
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let deadline = ContinuousClock.now.advanced(by: .seconds(30))
        var lastError = "no health response"
        var observed = "version not reported"
        while ContinuousClock.now.advanced(by: .seconds(2)) <= deadline, !Task.isCancelled {
            var route = "/v1/health"
            do {
                let client = try localClient(session: session)
                let health = try await client.health()
                guard health.status == "ok" else {
                    lastError = "health did not report ok"
                    try await Task.sleep(for: .milliseconds(250))
                    continue
                }
                route = "/v1/version"
                let info = try await client.serverInfo()
                // Log bounded single-line diagnostics without tokens, response bodies or URLs.
                let actual = String(decoding: info.engineVersion.utf8.prefix(80), as: UTF8.self).debugDescription
                let reported = info.engineBuild.map { String(decoding: $0.utf8.prefix(80), as: UTF8.self) }
                observed = "observed version=\(actual) build=\(reported ?? "none") api_version=\(info.apiVersion)"
                let sameEngine = build.map {
                    engineReportMatches(expected: $0, engineVersion: info.engineVersion, engineBuild: info.engineBuild)
                } ?? true
                if sameEngine && (!currentAPI || info.apiVersion == ClientVersion.current.apiVersion) {
                    writeEngineInstallLog("Health ok; \(observed).", to: log)
                    return true
                }
                lastError = "engine build or API version did not match"
            } catch MaxClientError.deviceTokenRejected {
                lastError = "\(route) returned HTTP 401"
            } catch MaxClientError.http(let statusCode, _) {
                lastError = "\(route) returned HTTP \(statusCode)"
            } catch {
                lastError = "\(route) failed (\(type(of: error)), code \((error as NSError).code))"
            }
            try? await Task.sleep(for: .milliseconds(250))
        }
        writeEngineInstallLog("Health failed: \(lastError); \(observed).", to: log)
        return false
    }

    /// The engine MaxAgent just started: always on the default port, because
    /// MaxAgent passes maxd no `MAX_PORT`, whatever port a test run gave the app.
    private func localClient(session: URLSession) throws -> MaxClient {
        let url = LocalEngine.baseURL(environment: [:])
        let token = try LocalDeviceToken.read(dataDirectory: root)
        return MaxClient(baseURL: url, deviceToken: token, session: session, diagnostics: .shared)
    }
}

/// Appends timestamped lines to engine-install.log; a failed write goes to the unified log instead.
nonisolated func writeEngineInstallLog(_ message: String, to log: FileHandle) {
    let text = engineInstallLogText(message, at: Date())
    guard !text.isEmpty else { return }
    do {
        try log.write(contentsOf: Data(text.utf8))
    } catch {
        Logger(subsystem: "dev.senoldogan.max", category: "engine")
            .error("Could not write engine install verdict: \(error.localizedDescription, privacy: .private)")
    }
}
