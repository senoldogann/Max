import Foundation

/// What the avatar does when the resolved state differs from the one on screen.
public enum AvatarTransition: Equatable, Sendable {
    /// The state on screen is already the right one.
    case keep
    /// Switch to this state now.
    case show(AvatarState)
    /// The state on screen has not been up for the minimum dwell yet; look again at this time.
    case holdUntil(Date)
}

/// How long a state stays on screen before a lower-priority state may replace it.
public let avatarMinimumDwell: TimeInterval = 1.2

/// The states that replace whatever is on screen without waiting for the dwell.
let preemptingStates: Set<AvatarState> = [.askRisky, .voiceLive, .blocked, .goalAchieved, .completed]

/// The anti-flicker rule from `docs/avatar-motion.md` section 4.
public func nextAvatarTransition(
    displayed: AvatarState,
    shownSince: Date,
    target: AvatarState,
    now: Date
) -> AvatarTransition {
    if target == displayed { return .keep }
    if preemptingStates.contains(target) { return .show(target) }
    let dwellEnds = shownSince.addingTimeInterval(avatarMinimumDwell)
    return now >= dwellEnds ? .show(target) : .holdUntil(dwellEnds)
}
