import Foundation

/// What the app should do about the engine's API version.
public enum Compatibility: Equatable, Sendable {
    /// Both sides speak the same API version.
    case ok
    /// The engine is older than the app: update Max on the Mac.
    case updateMac
    /// The app is older than the engine: update this app.
    case updateApp
}

/// The API version this build of MaxKit speaks.
///
/// Mirrors `API_VERSION` in `engine/src/maxd/api/app.py`; bump both together
/// when the API changes in a way an old client cannot read.
public struct ClientVersion: Equatable, Sendable {
    public let apiVersion: Int

    public init(apiVersion: Int) {
        self.apiVersion = apiVersion
    }

    /// The version the engine and the apps ship with together.
    public static let current = ClientVersion(apiVersion: 1)
}

/// Compares the engine's version with the app's, without touching the network.
///
/// A newer engine than the app means the app must update; a newer app than the
/// engine means maxd on the Mac must update. Equal versions are fine.
public func compatibility(server: VersionOut, client: ClientVersion) -> Compatibility {
    if server.apiVersion > client.apiVersion {
        return .updateApp
    }
    if server.apiVersion < client.apiVersion {
        return .updateMac
    }
    return .ok
}
