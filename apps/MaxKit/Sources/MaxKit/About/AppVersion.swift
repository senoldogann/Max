import Foundation

/// This app's marketing version and build, as Settings → About shows them.
public struct AppVersion: Equatable, Sendable {
    public let version: String
    public let build: String

    public init(version: String, build: String) {
        self.version = version
        self.build = build
    }
}

/// A version pair from an Info.plist, or nil when either value is missing
/// or empty: the About screen says it does not know rather than invent one.
public func appVersion(version: String?, build: String?) -> AppVersion? {
    guard let version, let build, !version.isEmpty, !build.isEmpty else { return nil }
    return AppVersion(version: version, build: build)
}

/// Reads `CFBundleShortVersionString` and `CFBundleVersion` from `bundle`.
public func readAppVersion(in bundle: Bundle) -> AppVersion? {
    appVersion(
        version: bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
        build: bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String
    )
}
