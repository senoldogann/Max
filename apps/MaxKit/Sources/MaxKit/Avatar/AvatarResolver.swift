import Foundation

/// A one-shot reaction waiting to play, from highest to lowest priority.
///
/// Each case has an event that fires it: a failed run, a goal the app
/// already listed moving to done, a memory tool call, a finished run.
public enum AvatarReaction: Int, Comparable, CaseIterable, Sendable {
    case blocked = 0
    case goalAchieved = 1
    case memorySaving = 2
    case completed = 3

    public var state: AvatarState {
        switch self {
        case .blocked: return .blocked
        case .goalAchieved: return .goalAchieved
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

/// The engine's memory-writing tools, exactly as `engine/src/maxd/agent/tools/memory.py`
/// registers them: `memory_write` replaces SOUL.md, `memory_edit` changes
/// MEMORY.md by keyed ops and `memory_append` adds one lasting fact.
/// `AvatarTests` reads the engine's registry, so a renamed tool fails a test
/// instead of silently losing its clip.
public let avatarMemoryWriteTools: Set<String> = ["memory_write", "memory_edit", "memory_append"]

/// The state a tool maps to, or nil when the tool has no state of its own.
public func avatarState(forTool name: String) -> AvatarState? {
    let tool = bareToolName(name)
    if tool.hasPrefix("desktop_") { return .desktopAct }
    if tool.hasPrefix("create_") || tool.hasPrefix("generate_") { return .creating }
    if tool.hasPrefix("draft_") { return .writing }
    if avatarMemoryWriteTools.contains(tool) { return .memorySaving }
    switch tool {
    case "browser_act", "browser_navigate", "browser_click", "browser_check": return .browserUse
    case "web_search", "browser_read", "browser_look", "browser_find", "read_file", "grep", "find": return .searching
    case "write_file": return .creating
    case "send_message", "edit_file": return .writing
    default: return nil
    }
}

/// The reactions one refreshed goals list earns: `goal_achieved` when a goal
/// the app already held moved to done.
///
/// A goal that arrives done is not a transition and plays nothing: that is a
/// new goal, or the first list after a launch, and neither is a goal being
/// marked done. No goal tool in `engine/src/maxd/agent/tools/goals.py` sets a
/// goal's status (`goal_update_progress` replaces the progress note only), so
/// the owner's mark in the goal menu is the trigger; a goal Max writes as done
/// is picked up by the next list the app loads, because the comparison is on
/// the list and not on who changed it.
public func goalAchievedReactions(from old: [Goal], to new: [Goal]) -> Set<AvatarReaction> {
    let done = Set(new.filter { $0.status == .done }.map(\.id))
    let moved = old.contains { $0.status != .done && done.contains($0.id) }
    return moved ? [.goalAchieved] : []
}

/// The tool name without the MCP server prefix the Claude CLI adds (`mcp__max__browser_act`).
func bareToolName(_ name: String) -> String {
    guard name.hasPrefix("mcp__"), let separator = name.range(of: "__", options: .backwards) else {
        return name
    }
    return String(name[separator.upperBound...])
}
