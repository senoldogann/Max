import Foundation

/// What one failed call to Max on the Mac says about why it failed.
///
/// The chat's read-only line names a likely cause from this and the last
/// time maxd answered. Those are the two facts the iPhone has while it is
/// unreachable, so the words it shows never claim more than it knows.
public enum UnreachableReason: Equatable, Sendable {
    /// This iPhone has no internet connection at all.
    case phoneOffline
    /// The Mac's tailnet address did not resolve, so Tailscale is off here.
    case tailscaleOff
    /// The call never reached Max on the Mac.
    case noAnswer
}

/// The reason one connection error leaves, from what the owner can act on:
/// a phone without the internet, a phone without Tailscale, or a Mac that
/// did not answer. Errors that are not about the network still count as no
/// answer: the chat is only read-only for a connection failure.
public func unreachableReason(for error: Error) -> UnreachableReason {
    switch ownerFacingFailure(for: error) {
    case .deviceOffline:
        return .phoneOffline
    case .tailnetUnreachable:
        return .tailscaleOff
    case .macNotAnswering, .timedOut, .notPaired, .updateNeeded, .unreadableAnswer,
        .notFound, .busy, .engineFailed, .other:
        return .noAnswer
    }
}

/// Why the iPhone probably cannot reach Max on the Mac.
///
/// Every case that blames the Mac carries the time it last answered, so
/// its sentence cannot be worded without when that was.
public enum OfflineCause: Equatable, Sendable {
    /// This iPhone is not on the internet.
    case phoneOffline
    /// Tailscale is off on this iPhone.
    case tailscaleOff
    /// maxd answered `lastSeenAt` and then went quiet: the Mac went to sleep.
    case macAsleep(lastSeenAt: Date)
    /// maxd has not answered since `lastSeenAt`, long ago enough that the
    /// Mac is off or off the network, or Max is not running.
    case macOffTheNetwork(lastSeenAt: Date)
    /// This iPhone has never reached Max on this Mac.
    case neverReached
}

/// How recently maxd must have answered for a loss to read as the Mac going
/// to sleep. A Mac falls asleep after minutes without use and the watch
/// notices within seconds, so a contact this fresh means the Mac went quiet
/// under its owner; an older one means it has been gone for hours.
public let offlineAsleepWindow: TimeInterval = 20 * 60

/// The likely cause of one lost connection, as a pure function of the failed
/// call and the last time maxd answered.
///
/// A failure the owner caused on this iPhone keeps its own cause whatever the
/// history says: turning on the internet or Tailscale is the whole fix. With
/// a Mac that simply stopped answering, a recent answer reads as sleep and an
/// older one, or none at all, reads as the Mac being off or off the network.
public func offlineCause(
    reason: UnreachableReason,
    lastSeenAt: Date?,
    now: Date
) -> OfflineCause {
    switch reason {
    case .phoneOffline:
        return .phoneOffline
    case .tailscaleOff:
        return .tailscaleOff
    case .noAnswer:
        guard let lastSeenAt else { return .neverReached }
        if now.timeIntervalSince(lastSeenAt) <= offlineAsleepWindow {
            return .macAsleep(lastSeenAt: lastSeenAt)
        }
        return .macOffTheNetwork(lastSeenAt: lastSeenAt)
    }
}

/// How long ago maxd last answered, coarsely: "just now", "5 min ago",
/// "3 hours ago", "4 days ago", "2 weeks ago". The gap is the point of the
/// sentence, so minutes turn into hours and days once the length of the
/// gap is what the owner needs to read.
func lastSeenAgoText(_ date: Date, now: Date, locale: Locale) -> String {
    let seconds = now.timeIntervalSince(date)
    if seconds < 60 {
        return String(
            localized: LocalizedStringResource("just now", table: "Shared", locale: locale, bundle: .module)
        )
    }
    if seconds < 3600 {
        return String(
            localized: LocalizedStringResource(
                "\(Int(seconds / 60)) min ago", table: "Shared", locale: locale, bundle: .module
            )
        )
    }
    if seconds < 86_400 {
        return String(
            localized: LocalizedStringResource(
                "\(Int(seconds / 3600)) hours ago", table: "Chat", locale: locale, bundle: .module
            )
        )
    }
    if seconds < 7 * 86_400 {
        return String(
            localized: LocalizedStringResource(
                "\(Int(seconds / 86_400)) days ago", table: "Chat", locale: locale, bundle: .module
            )
        )
    }
    return String(
        localized: LocalizedStringResource(
            "\(Int(seconds / (7 * 86_400))) weeks ago", table: "Chat", locale: locale, bundle: .module
        )
    )
}

/// Why the phone probably cannot reach Max on the Mac, and what to do about
/// it: the sentence after the line's headline, which names Max on the Mac,
/// so these sentences refer back to it instead of naming it again.
func offlineCauseSentence(cause: OfflineCause, now: Date, locale: Locale) -> String {
    switch cause {
    case .phoneOffline:
        return String(
            localized: LocalizedStringResource(
                "This iPhone is offline. Connect it to the internet, then try again.", table: "Chat",
                locale: locale, bundle: .module
            )
        )
    case .tailscaleOff:
        return String(
            localized: LocalizedStringResource(
                "Tailscale is off on this iPhone. Turn it on, then try again.", table: "Chat",
                locale: locale, bundle: .module
            )
        )
    case .macAsleep(let lastSeenAt):
        return String(
            localized: LocalizedStringResource(
                "It was last seen \(lastSeenAgoText(lastSeenAt, now: now, locale: locale)) and has gone quiet, so your Mac is probably asleep. Wake it, then try again.", table: "Chat",
                locale: locale, bundle: .module
            )
        )
    case .macOffTheNetwork(let lastSeenAt):
        return String(
            localized: LocalizedStringResource(
                "It was last seen \(lastSeenAgoText(lastSeenAt, now: now, locale: locale)), so the Mac is off or off the network, or Max is not running. Check the Mac, then try again.", table: "Chat",
                locale: locale, bundle: .module
            )
        )
    case .neverReached:
        return String(
            localized: LocalizedStringResource(
                "This iPhone hasn’t reached it yet. Check that the Mac is awake, running Max, and on Tailscale, then try again.", table: "Chat",
                locale: locale, bundle: .module
            )
        )
    }
}
