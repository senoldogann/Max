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

    /// The state as VoiceOver reads it, from the MaxKit catalog.
    /// The raw value stays the clip key and is never shown.
    public var spokenLabel: String {
        switch self {
        case .idle: return String(localized: "Idle", bundle: .module)
        case .thinking: return String(localized: "Thinking", bundle: .module)
        case .searching: return String(localized: "Searching", bundle: .module)
        case .browserUse: return String(localized: "Using the browser", bundle: .module)
        case .desktopAct: return String(localized: "Using the Mac", bundle: .module)
        case .writing: return String(localized: "Writing", bundle: .module)
        case .creating: return String(localized: "Creating", bundle: .module)
        case .voiceLive: return String(localized: "Voice live", bundle: .module)
        case .askRisky: return String(localized: "Asking about a risky action", bundle: .module)
        case .scheduleRun: return String(localized: "Running a schedule", bundle: .module)
        case .sleeping: return String(localized: "Sleeping", bundle: .module)
        case .memorySaving: return String(localized: "Saving a memory", bundle: .module)
        case .completed: return String(localized: "Done", bundle: .module)
        case .goalAchieved: return String(localized: "Goal achieved", bundle: .module)
        case .blocked: return String(localized: "Blocked", bundle: .module)
        }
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

    /// The static master frame every clip starts and ends on, shown under the video: the
    /// 2048 px master scaled once to 384 px, enough for the largest (112 pt) avatar at 3x.
    /// Decoding the master itself held 16 MB and cost the main thread a full-size JPEG
    /// decode on the first frame that showed it.
    public static let masterImageName = "max-avatar-still-384"
}
