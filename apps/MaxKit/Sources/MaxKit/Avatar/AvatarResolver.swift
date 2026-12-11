import Foundation

/// A one-shot reaction waiting to play, from highest to lowest priority.
///
/// Each case has an event in the chat transcript that fires it: a failed
/// run, a memory tool call, a finished run. The `goal_achieved` clip has
/// no reaction because no event the apps receive says a goal was reached.
public enum AvatarReaction: Int, Comparable, CaseIterable, Sendable {
    case blocked = 0
    case memorySaving = 1
    case completed = 2

    public var state: AvatarState {
        switch self {
        case .blocked: return .blocked
        case .memorySaving: return .memorySaving
        case .completed: return .completed
        }
    }

    public static func < (lhs: AvatarReaction, rhs: AvatarReaction) -> Bool {
        lhs.rawValue < rhs.rawValue
    }
}

/// Everything the avatar needs to know about maxd at one moment.
public struct AvatarSnapshot: Equatable, Sendable {
    public var isConnected: Bool
    public var isVoiceActive: Bool
    public var isAwaitingApproval: Bool
    /// Reactions that fired and have not finished playing yet.
    public var pendingReactions: Set<AvatarReaction>
    /// The tool the active run is executing, as the provider names it (`mcp__max__` prefix allowed).
    public var activeToolName: String?
    /// Characters of assistant text streamed in the current turn.
    public var streamedTextLength: Int
    public var hasInteractiveRun: Bool
    public var hasScheduledRun: Bool

    public init(
        isConnected: Bool,
        isVoiceActive: Bool,
        isAwaitingApproval: Bool,
        pendingReactions: Set<AvatarReaction>,
        activeToolName: String?,
        streamedTextLength: Int,
        hasInteractiveRun: Bool,
        hasScheduledRun: Bool
    ) {
        self.isConnected = isConnected
        self.isVoiceActive = isVoiceActive
        self.isAwaitingApproval = isAwaitingApproval
        self.pendingReactions = pendingReactions
        self.activeToolName = activeToolName
        self.streamedTextLength = streamedTextLength
        self.hasInteractiveRun = hasInteractiveRun
        self.hasScheduledRun = hasScheduledRun
    }
}

/// The state to show for a snapshot, by the precedence in `docs/avatar-motion.md` section 3.
public func resolveAvatarState(_ snapshot: AvatarSnapshot) -> AvatarState {
    if !snapshot.isConnected { return .sleeping }
    if snapshot.isVoiceActive { return .voiceLive }
    if snapshot.isAwaitingApproval { return .askRisky }
    if let reaction = snapshot.pendingReactions.min() { return reaction.state }
    guard snapshot.hasInteractiveRun || snapshot.hasScheduledRun else { return .idle }
    if let tool = snapshot.activeToolName, let state = avatarState(forTool: tool) { return state }
    if snapshot.streamedTextLength > writingThreshold { return .writing }
    return snapshot.hasInteractiveRun ? .thinking : .scheduleRun
}

/// Streamed text longer than this many characters shows `writing`.
let writingThreshold = 40

/// The state a tool maps to, or nil when the tool has no state of its own.
public func avatarState(forTool name: String) -> AvatarState? {
    let tool = bareToolName(name)
    if tool.hasPrefix("desktop_") { return .desktopAct }
    if tool.hasPrefix("create_") || tool.hasPrefix("generate_") { return .creating }
    if tool.hasPrefix("draft_") { return .writing }
    switch tool {
    case "browser_act", "browser_navigate", "browser_click", "browser_check": return .browserUse
    case "web_search", "browser_read", "browser_look", "browser_find", "read_file", "grep", "find": return .searching
    case "memory_write", "memory_append": return .memorySaving
    case "write_file": return .creating
    case "send_message", "edit_file": return .writing
    default: return nil
    }
}

/// The tool name without the MCP server prefix the Claude CLI adds (`mcp__max__browser_act`).
func bareToolName(_ name: String) -> String {
    guard name.hasPrefix("mcp__"), let separator = name.range(of: "__", options: .backwards) else {
        return name
    }
    return String(name[separator.upperBound...])
}
