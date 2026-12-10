import Foundation

/// What the app learned from the engine's version handshake.
public enum VersionHandshake: Equatable, Sendable {
    /// Both sides speak the same API version; the app goes on as usual.
    case compatible
    /// The engine is older than the app: Max on the Mac needs the update.
    case updateMac(engineApiVersion: Int, appApiVersion: Int)
    /// The app is older than the engine: this app needs the update.
    case updateApp(engineApiVersion: Int, appApiVersion: Int)
    /// maxd did not answer: the caller keeps its behaviour for a lost Mac.
    case unreachable
    /// maxd answered without a version this build can read, or refused the
    /// token: the caller keeps its usual error handling.
    case unreadable
}

/// Turns the answer to `serverInfo()` into what the app should do, without
/// touching the network.
///
/// Only a version mismatch asks for an update. A Mac that does not answer and
/// an answer the app cannot read leave the caller on its usual path, so a lost
/// engine never turns into an update message.
public func versionHandshake(_ result: Result<VersionOut, Error>) -> VersionHandshake {
    switch result {
    case .success(let server):
        let app = ClientVersion.current.apiVersion
        switch compatibility(server: server, client: .current) {
        case .ok:
            return .compatible
        case .updateMac:
            return .updateMac(engineApiVersion: server.apiVersion, appApiVersion: app)
        case .updateApp:
            return .updateApp(engineApiVersion: server.apiVersion, appApiVersion: app)
        }
    case .failure(let error):
        return isConnectionError(error) ? .unreachable : .unreadable
    }
}
