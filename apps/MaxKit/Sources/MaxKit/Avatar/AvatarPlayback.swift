import Foundation

/// Whether an avatar clip may play, from everything that can stop it.
///
/// The clips are 720 px HEVC-with-alpha at 24 fps, drawn in a frame of
/// 108–216 pt depending on the avatar size, so a playing clip is a steady
/// decode-and-composite cost for as long as it is on screen (task 793).
/// Video therefore plays only while it can be seen and the device is not
/// saving power: the scene is active, Reduce Motion is off, Low Power Mode
/// is off, the window is visible (on the Mac a minimized or fully occluded
/// window keeps an active scene), and the idle clip has not settled to the
/// still after its first loops. Everywhere else the still shows, with the
/// state's accent dot.
public struct AvatarPlaybackConditions: Equatable, Sendable {
    public var sceneIsActive: Bool
    public var reduceMotion: Bool
    public var lowPowerMode: Bool
    public var windowIsVisible: Bool
    public var idleHasSettled: Bool

    public init(
        sceneIsActive: Bool,
        reduceMotion: Bool,
        lowPowerMode: Bool,
        windowIsVisible: Bool,
        idleHasSettled: Bool
    ) {
        self.sceneIsActive = sceneIsActive
        self.reduceMotion = reduceMotion
        self.lowPowerMode = lowPowerMode
        self.windowIsVisible = windowIsVisible
        self.idleHasSettled = idleHasSettled
    }
}

/// The one playback decision every avatar surface shares.
public func avatarPlaysVideo(_ conditions: AvatarPlaybackConditions) -> Bool {
    conditions.sceneIsActive
        && !conditions.reduceMotion
        && !conditions.lowPowerMode
        && conditions.windowIsVisible
        && !conditions.idleHasSettled
}

/// How long the idle clip loops before it settles to the still: two of its
/// 8-second loops. Any state change starts it again.
public let avatarIdleSettleSeconds: TimeInterval = 16
