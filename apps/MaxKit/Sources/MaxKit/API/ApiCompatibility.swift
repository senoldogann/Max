import Foundation
import os

private let apiCompatibilityLogger = Logger(
    subsystem: "dev.senoldogan.max", category: "ApiCompatibility"
)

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
/// Mirrors `API_VERSION` in `engine/src/maxd/api/auth.py`; bump both together
/// when the API changes in a way an old client cannot read.
public struct ClientVersion: Equatable, Sendable {
    public let apiVersion: Int

    public init(apiVersion: Int) {
        self.apiVersion = apiVersion
    }

    /// The API version this build of MaxKit speaks.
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

/// The side a 426 answer asks the owner to update, from the engine's API
/// version in its `detail` object, or flat in the live view's
/// refusal message (`api_version` in
/// `engine/src/maxd/api/auth.py`): a newer engine than this build means
/// this app updates, an older engine means Max on the Mac updates. A body
/// without a readable version, or one naming this build's own version,
/// falls back to this app: the engine refused this build, and its own
/// sentence defaults the same way when it cannot tell the sides apart.
/// The fallback is never silent: it logs one warning with the first
/// `loggedBodyLimit` characters of the body, since a 426 from a proxy can
/// be a whole page.
public func updateNeededSide(body: String, client: ClientVersion) -> UpdateSide {
    struct Envelope: Decodable {
        struct Detail: Decodable {
            let apiVersion: Int

            enum CodingKeys: String, CodingKey {
                case apiVersion = "api_version"
            }
        }
        let detail: Detail
    }
    /// The live view's refusal is flat, with no `detail` wrapper: the
    /// socket sends `LiveVersionMismatchMessage` (`code`, `error`,
    /// `api_version`) before the 4426 close.
    struct Flat: Decodable {
        let apiVersion: Int

        enum CodingKeys: String, CodingKey {
            case apiVersion = "api_version"
        }
    }
    let data = Data(body.utf8)
    let engineVersion =
        (try? JSONDecoder().decode(Envelope.self, from: data))?.detail.apiVersion
        ?? (try? JSONDecoder().decode(Flat.self, from: data))?.apiVersion
    guard let engineVersion else {
        apiCompatibilityLogger.warning(
            "426 body has no readable api_version, naming this app: \(loggedBody(body), privacy: .public)"
        )
        return .app
    }
    if engineVersion < client.apiVersion {
        return .mac
    }
    if engineVersion == client.apiVersion {
        apiCompatibilityLogger.warning(
            "426 body names this build's own api_version, naming this app: \(loggedBody(body), privacy: .public)"
        )
    }
    return .app
}

/// How many characters of a 426 body the fallback warning logs.
let loggedBodyLimit = 512

/// The part of a 426 body the fallback warning logs: its first
/// `loggedBodyLimit` characters.
func loggedBody(_ body: String) -> String {
    String(body.prefix(loggedBodyLimit))
}

/// The sentence for an update-needed state, naming the side to update:
/// the same words whether the version gate found the mismatch at connect
/// or a 426 refused this build mid-session.
public func updateNeededMessage(side: UpdateSide) -> String {
    updateNeededMessage(side: side, locale: .current)
}

/// `updateNeededMessage(side:)` in one locale, so tests can pin the
/// English and Turkish words each side ships with.
public func updateNeededMessage(side: UpdateSide, locale: Locale) -> String {
    switch side {
    case .app:
        return String(
            localized: LocalizedStringResource(
                "Update this app: maxd no longer speaks API version \(ClientVersion.current.apiVersion).", table: "API",
                locale: locale,
                bundle: .module
            )
        )
    case .mac:
        return String(
            localized: LocalizedStringResource(
                "Update Max on the Mac: maxd no longer speaks API version \(ClientVersion.current.apiVersion).", table: "API",
                locale: locale,
                bundle: .module
            )
        )
    }
}
