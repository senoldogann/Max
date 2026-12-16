import Foundation

/// The pill's pure rules (tasks 830, 933, 937, 943): absent only
/// on a verified off; unverified always shows as checking.

/// How old the last policy fetch may be before a watch poll refetches
/// it. Appearing and returning to the foreground refetch at once;
/// this bounds how long a toggle on another device can leave the
/// pill stale while the chat stays open (docs/never-ask.md).
public let neverAskPillRefreshInterval: TimeInterval = 15

/// How long a read stays verified: two refresh intervals.
public let neverAskVerificationExpiry: TimeInterval = 30

public enum NeverAskIndicator: Equatable, Sendable {
    case hidden, on, checking
}

/// One connection's state. The connection is the pairing, named
/// by its generation, not its endpoint alone: a re-pair or a
/// replaced local token can land on the same address, and the
/// previous pairing's reading must not verify the new one
/// (task 937). Only the bound connection records; a replaced
/// client's late answer or failure changes nothing.
public struct NeverAskIndicatorState: Equatable, Sendable {
    public struct Reading: Equatable, Sendable {
        public var on: Bool
        public var revision: Int
        public var verifiedAt: Date
    }

    /// The bound pairing's generation; nil until one binds.
    public var connection: String?
    /// Whether the engine lists `never_ask`; nil until settled.
    public var supported: Bool?
    /// When that capability answer was fetched, so a cached copy
    /// replayed later keeps its original age (task 943).
    public var supportedAt: Date?
    public var reading: Reading?
    public var lastAttemptFailed = false
    /// Set by the store's timer at expiry, to re-render checking.
    public var verificationExpired = false

    public init() {}

    /// The current pairing taking over: the same pairing keeps
    /// its state; a genuine replacement starts fresh, its
    /// stored revision cleared with the rest, so its first pill
    /// is checking until it verifies for itself.
    public func binding(to connection: String) -> NeverAskIndicatorState {
        guard self.connection != connection else { return self }
        var fresh = NeverAskIndicatorState()
        fresh.connection = connection
        return fresh
    }

    /// Checking unless verified (a verified on failing or expiring
    /// becomes checking, never hidden); hidden only on a fresh
    /// verified off or a known-unsupported engine. Another
    /// connection's state never shows for this one.
    public func indicator(for connection: String, now: Date) -> NeverAskIndicator {
        guard self.connection == connection else { return .checking }
        if supported == false { return .hidden }
        guard let reading, !lastAttemptFailed, !verificationExpired,
            now.timeIntervalSince(reading.verifiedAt) < neverAskVerificationExpiry
        else { return .checking }
        return reading.on ? .on : .hidden
    }

    /// A policy answer verified at `at`; an older revision is a
    /// stale fetch and changes nothing, failure flag included.
    /// A fresh answer is itself proof the engine has the mode, so
    /// it beats an older unsupported reading (task 937): a
    /// successful Settings adopt after an unsupported snapshot
    /// shows the active pill instead of hiding it.
    public func recording(
        on: Bool, revision: Int, connection: String, at: Date
    ) -> NeverAskIndicatorState {
        guard self.connection == connection else { return self }
        if let reading, revision < reading.revision { return self }
        var next = self
        next.supported = true
        next.reading = Reading(on: on, revision: revision, verifiedAt: at)
        next.lastAttemptFailed = false
        next.verificationExpired = false
        return next
    }

    /// A failed read or toggle: unverified until the next answer.
    /// Another connection's failure changes nothing.
    public func recordingFailure(connection: String) -> NeverAskIndicatorState {
        guard self.connection == connection else { return self }
        var next = self
        next.lastAttemptFailed = true
        return next
    }

    /// A capability answer fetched at `at`. Within one pairing, a
    /// reading from cached engine info never overrides newer
    /// successful policy evidence (task 943): foreground refresh
    /// runs before the watch polls a newly authenticated version,
    /// so its cached "unsupported" must not hide an "on" Settings
    /// already read fresh. Only a capability reading newer than
    /// that evidence changes the indicator; an older capability
    /// answer than the last one is stale either way. Support
    /// changing drops the reading (upgraded/downgraded engine);
    /// support learned first keeps it.
    public func recordingSupport(
        _ supported: Bool, connection: String, at: Date
    ) -> NeverAskIndicatorState {
        guard self.connection == connection else { return self }
        if let reading, at <= reading.verifiedAt { return self }
        if let supportedAt, at < supportedAt { return self }
        var next = self
        next.supportedAt = at
        guard self.supported != supported else { return next }
        next.supported = supported
        if self.supported != nil || !supported {
            next.reading = nil
            next.lastAttemptFailed = false
            next.verificationExpired = false
        }
        return next
    }
}

/// Whether a policy fetch is due: none has been attempted, or the
/// last attempt is at least `interval` old. A clock that moved
/// backwards makes the age negative, which is not due; the forced
/// refetches on appear and foreground still run.
public func neverAskRefreshDue(
    lastAttempt: Date?, now: Date, interval: TimeInterval
) -> Bool {
    guard let lastAttempt else { return true }
    return now.timeIntervalSince(lastAttempt) >= interval
}
