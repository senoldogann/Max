import Foundation

/// The last time maxd answered this iPhone, kept in `UserDefaults` so the
/// read-only chat can name a cause after a cold start or a relaunch.
///
/// The engine keeps the same fact on its side as each device's
/// `last_seen_at`; this is the copy the phone can read while it cannot ask.
/// It stays on the main actor with the session that owns it, like the
/// `UserDefaults` it writes.
public struct LastReachedStore {
    /// The `UserDefaults` key holding the time as seconds since 1970.
    public static let defaultsKey = "lastReachedMacAt"

    private let defaults: UserDefaults

    public init(defaults: UserDefaults) {
        self.defaults = defaults
    }

    /// The stored time, or nil when this phone has not reached maxd yet.
    public func load() -> Date? {
        let seconds = defaults.double(forKey: Self.defaultsKey)
        guard seconds > 0 else { return nil }
        return Date(timeIntervalSince1970: seconds)
    }

    public func save(_ date: Date) {
        defaults.set(date.timeIntervalSince1970, forKey: Self.defaultsKey)
    }
}

/// How stale the stored time may get before the next contact rewrites it:
/// the watch polls every two seconds, and a minute of slack in the stored
/// copy changes nothing in the offline line's words.
public let lastReachedWriteInterval: TimeInterval = 60

/// Whether a contact at `now` needs writing: the first one, or one at least
/// `lastReachedWriteInterval` past what is stored, so polling does not write
/// defaults on every tick.
public func shouldSaveLastReached(stored: Date?, now: Date) -> Bool {
    guard let stored else { return true }
    return now.timeIntervalSince(stored) >= lastReachedWriteInterval
}
