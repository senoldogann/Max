import Foundation

/// What the miniature mascot perched on the composer's top edge is doing.
public enum ComposerMascotMode: String, Equatable, Sendable {
    case hidden
    case peeking
}

/// Resolves the composer rim mascot's mode from the chat screen's current
/// state (task 898). The mascot watches the owner type: it is hidden
/// while the composer text is empty — including right after a send,
/// which clears the draft while the run starts — appears once there is
/// text, and hides again when the text is cleared or sent. A running
/// answer does not keep it on the rim by itself.
public func resolveComposerMascotMode(
    draftText: String,
    isBehindDrawer: Bool,
    isReadOnly: Bool
) -> ComposerMascotMode {
    guard !isBehindDrawer, !isReadOnly else { return .hidden }
    let hasText = !draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    return hasText ? .peeking : .hidden
}

/// Horizontal fraction along the composer's top edge while peeking at typed text.
public func composerPeekFraction(draftLength: Int) -> Double {
    let clamped = min(max(draftLength, 0), 80)
    return 0.16 + (Double(clamped) / 80.0) * 0.62
}
