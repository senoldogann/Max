import Foundation

/// How long a main list (Feed, Ideas, Goals, Schedules) stays fresh after a load. A tab
/// switch or a sheet opening within this time shows what is already there instead of
/// fetching and rebuilding every row again; pull to refresh always loads.
public let screenFreshnessInterval: TimeInterval = 60

/// Whether a list that last loaded at `loadedAt` loads again when its screen appears at
/// `now`. Never loaded, older than `maxAge`, or a clock that went backwards: load.
public func needsReloadOnAppear(loadedAt: Date?, now: Date, maxAge: TimeInterval) -> Bool {
    guard let loadedAt else { return true }
    let age = now.timeIntervalSince(loadedAt)
    return age < 0 || age >= maxAge
}
