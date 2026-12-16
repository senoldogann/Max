import Foundation

/// The 15 animated states of the Max avatar.
///
/// The raw value is the state key in `assets/brand/manifest.json`, and each state's clip
/// ships as `<raw value>-alpha.mov` (HEVC with alpha) in the MaxKit bundle.
/// `docs/avatar-motion.md` says when each state shows.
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
        case .askRisky, .goalAchieved: return .statusAmber
        case .sleeping: return .textTertiary
        case .blocked: return .destructive
        default: return .statusBlue
        }
    }

    /// The clip's file name in the MaxKit bundle, without the extension.
    public var clipName: String {
        "\(rawValue)-alpha"
    }

    /// The state as VoiceOver reads it, from the MaxKit catalog.
    /// The raw value stays the clip key and is never shown.
    public var spokenLabel: String {
        switch self {
        case .idle: return String(localized: "Idle", table: "Avatar", bundle: .module)
        case .thinking: return String(localized: "Thinking", table: "Avatar", bundle: .module)
        case .searching: return String(localized: "Searching", table: "Avatar", bundle: .module)
        case .browserUse: return String(localized: "Using the browser", table: "Chat", bundle: .module)
        case .desktopAct: return String(localized: "Using the Mac", table: "Avatar", bundle: .module)
        case .writing: return String(localized: "Writing", table: "Avatar", bundle: .module)
        case .creating: return String(localized: "Creating", table: "Avatar", bundle: .module)
        case .voiceLive: return String(localized: "Voice live", table: "Avatar", bundle: .module)
        case .askRisky: return String(localized: "Asking about a risky action", table: "Avatar", bundle: .module)
        case .scheduleRun: return String(localized: "Running a schedule", table: "Avatar", bundle: .module)
        case .sleeping: return String(localized: "Sleeping", table: "Avatar", bundle: .module)
        case .memorySaving: return String(localized: "Saving a memory", table: "Avatar", bundle: .module)
        case .completed: return String(localized: "Done", table: "Shared", bundle: .module)
        case .goalAchieved: return String(localized: "Goal achieved", table: "Avatar", bundle: .module)
        case .blocked: return String(localized: "Blocked", table: "Avatar", bundle: .module)
        }
    }
}

/// Where the avatar media lives in the MaxKit bundle.
public enum AvatarMedia {
    /// The clip for a state.
    ///
    /// Raises a precondition failure when the clip is missing, because that is a packaging bug.
    public static func clipURL(for state: AvatarState) -> URL {
        guard let url = Bundle.module.url(forResource: state.clipName, withExtension: "mov") else {
            preconditionFailure("MaxKit is missing the avatar clip \(state.clipName).mov")
        }
        return url
    }

    /// The transparent still every clip starts and ends on, shown before a clip's first frame,
    /// in the background and under Reduce Motion: a 720 px PNG framed exactly like the 720 px
    /// clips, so the two never differ in size or place. The apps never decode the
    /// 2048 px cutout.
    public static let stillImageName = "max-avatar-still"
}
