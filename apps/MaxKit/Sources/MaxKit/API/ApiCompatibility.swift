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
    public static let current = ClientVersion(apiVersion: 3)

    /// The header every protected device request carries, so the engine can
    /// refuse a build that speaks another API version with 426 instead of
    /// serving it a contract it cannot read. Version discovery
    /// (`GET /v1/version`) and the pre-auth pairing exchange send no header.
    public static let apiHeaderField = "X-Max-API"

    /// The header's value: this build's API version.
    public var apiHeaderValue: String {
        String(apiVersion)
    }
}

/// Which side a version mismatch asks the owner to update.
public enum UpdateSide: Equatable, Sendable {
    /// The engine is older than the app: Max on the Mac needs the update.
    case mac
    /// The app is older than the engine: this app needs the update.
    case app
}

/// The side a comparison asks to update, or nil when the versions agree.
///
/// Kept next to `compatibility` so a screen takes its title from the same value
/// the sentence is built from, and the two can never name different sides.
public func updateSide(_ result: Compatibility) -> UpdateSide? {
    switch result {
    case .ok:
        return nil
    case .updateMac:
        return .mac
    case .updateApp:
        return .app
    }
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

/// The sentence for an update-needed state, naming the side to update:
/// the same words whether the version gate found the mismatch at connect
/// or a 426 refused this build mid-session.
public func updateNeededMessage(side: UpdateSide) -> String {
    switch side {
    case .app:
        return String(
            localized: "Update this app: maxd no longer speaks API version \(ClientVersion.current.apiVersion).",
            bundle: .module
        )
    case .mac:
        return String(
            localized: "Update Max on the Mac: maxd no longer speaks API version \(ClientVersion.current.apiVersion).",
            bundle: .module
        )
    }
}
