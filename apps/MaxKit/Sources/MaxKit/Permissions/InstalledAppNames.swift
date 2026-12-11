#if os(macOS)
import AppKit

/// The names of the apps behind these bundle IDs on this Mac, for the
/// Automation rows: "Safari", not "com.apple.Safari". A thin adapter over
/// Launch Services; an app that is not installed is left out of the map,
/// and `permissionRows(_:appNames:)` then shows its bundle ID.
@MainActor
public func installedAppNames(bundleIDs: [String]) -> [String: String] {
    var names: [String: String] = [:]
    for bundleID in bundleIDs {
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID)
        else { continue }
        let name = FileManager.default.displayName(atPath: url.path)
        names[bundleID] = name.hasSuffix(".app") ? String(name.dropLast(4)) : name
    }
    return names
}
#endif
