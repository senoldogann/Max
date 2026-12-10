import Foundation

/// The 15 animated states of the Max avatar.
///
/// The raw value is the state key in `assets/brand/manifest.json`, and each state's clip
/// ships as `<raw value>-square.mp4` in the MaxKit bundle. `docs/avatar-motion.md` says when
/// each state shows.
public enum AvatarState: String, CaseIterable, Sendable {
    case idle
    case thinking
    case searching
    case browserUse = "browser_use"
    case desktopAct = "desktop_act"
    case writing
    case creating
    case voiceLive = "voice_live"
    case askRisky = "ask_risky"
    case scheduleRun = "schedule_run"
    case sleeping
    case memorySaving = "memory_saving"
    case completed
    case goalAchieved = "goal_achieved"
    case blocked

    /// Whether the clip loops; the four reactions play once and hand back to the underlying state.
    public var loops: Bool {
        switch self {
        case .memorySaving, .completed, .goalAchieved, .blocked: return false
        default: return true
        }
    }

    /// The color of the status dot shown where the clip cannot play (menu bar, reduce motion).
    public var accent: MaxTheme.ColorToken {
        switch self {
        case .idle, .completed: return .statusGreen
        case .askRisky, .goalAchieved: return .badgeYellow
        case .sleeping: return .textTertiary
        case .blocked: return .destructive
        default: return .statusBlue
        }
    }

    /// The clip's file name in the MaxKit bundle, without the extension.
    public var clipName: String {
        "\(rawValue)-square"
    }
}

/// Where the avatar media lives in the MaxKit bundle.
public enum AvatarMedia {
    /// The clip for a state.
    ///
    /// Raises a precondition failure when the clip is missing, because that is a packaging bug.
    public static func clipURL(for state: AvatarState) -> URL {
        guard let url = Bundle.module.url(forResource: state.clipName, withExtension: "mp4") else {
            preconditionFailure("MaxKit is missing the avatar clip \(state.clipName).mp4")
        }
        return url
    }

    /// The static master frame every clip starts and ends on, shown under the video.
    public static let masterImageName = "max-avatar-master"
}
