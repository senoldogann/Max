import Foundation

/// The pill's pure rules (tasks 830, 933): absent only on a
/// verified off; unverified always shows as checking.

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

/// One endpoint's state; an engine switch starts fresh.
public struct NeverAskIndicatorState: Equatable, Sendable {
    public struct Reading: Equatable, Sendable {
        public var on: Bool
        public var revision: Int
        public var verifiedAt: Date
    }

    public var endpoint: String?
    /// Whether the engine lists `never_ask`; nil until settled.
    public var supported: Bool?
    public var reading: Reading?
    public var lastAttemptFailed = false
    /// Set by the store's timer at expiry, to re-render checking.
    public var verificationExpired = false

    public init() {}

    /// Checking unless verified (a verified on failing or expiring
    /// becomes checking, never hidden); hidden only on a fresh
    /// verified off or a known-unsupported engine.
    public func indicator(forEndpoint endpoint: String, now: Date) -> NeverAskIndicator {
        guard self.endpoint == endpoint else { return .checking }
        if supported == false { return .hidden }
        guard let reading, !lastAttemptFailed, !verificationExpired,
            now.timeIntervalSince(reading.verifiedAt) < neverAskVerificationExpiry
        else { return .checking }
        return reading.on ? .on : .hidden
    }

    /// A policy answer verified at `at`; an older revision is a
    /// stale fetch and changes nothing, failure flag included.
    public func recording(
        on: Bool, revision: Int, endpoint: String, at: Date
    ) -> NeverAskIndicatorState {
        guard self.endpoint == endpoint else {
            var fresh = NeverAskIndicatorState()
            fresh.endpoint = endpoint
            fresh.reading = Reading(on: on, revision: revision, verifiedAt: at)
            return fresh
        }
        if let reading, revision < reading.revision { return self }
        var next = self
        next.reading = Reading(on: on, revision: revision, verifiedAt: at)
        next.lastAttemptFailed = false
        next.verificationExpired = false
        return next
    }

    /// A failed read or toggle: unverified until the next answer.
    /// Another endpoint's failure changes nothing.
    public func recordingFailure(endpoint: String) -> NeverAskIndicatorState {
        guard self.endpoint == nil || self.endpoint == endpoint else { return self }
        var next = self
        next.endpoint = endpoint
        next.lastAttemptFailed = true
        return next
    }

    /// Support learned first keeps any reading; support changing
    /// either way drops it (upgraded/downgraded engine).
    public func recordingSupport(
        _ supported: Bool, endpoint: String
    ) -> NeverAskIndicatorState {
        guard self.endpoint == endpoint else {
            var fresh = NeverAskIndicatorState()
            fresh.endpoint = endpoint
            fresh.supported = supported
            return fresh
        }
        if self.supported == supported { return self }
        var next = self
        next.supported = supported
        if self.supported != nil {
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
