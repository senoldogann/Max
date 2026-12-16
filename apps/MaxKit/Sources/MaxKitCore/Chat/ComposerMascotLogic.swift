import Foundation

/// What the miniature mascot perched on the composer's top edge is doing.
public enum ComposerMascotMode: String, Equatable, Sendable {
    case hidden
    case peeking
    case patrolling
}

/// Resolves the composer rim mascot's mode from the chat screen's current state.
public func resolveComposerMascotMode(
    isRunning: Bool,
    isComposerFocused: Bool,
    isBehindDrawer: Bool,
    isReadOnly: Bool
) -> ComposerMascotMode {
    guard !isBehindDrawer, !isReadOnly else { return .hidden }
    if isRunning { return .patrolling }
    if isComposerFocused { return .peeking }
    return .hidden
}

/// One random patrol leg along the composer's top edge.
public struct ComposerPatrolLeg: Equatable, Sendable {
    public let targetFraction: Double
    public let facingRight: Bool
    public let travelSeconds: Double
    public let pauseSeconds: Double

    public init(targetFraction: Double, facingRight: Bool, travelSeconds: Double, pauseSeconds: Double) {
        self.targetFraction = targetFraction
        self.facingRight = facingRight
        self.travelSeconds = travelSeconds
        self.pauseSeconds = pauseSeconds
    }
}

/// Computes the next random patrol leg across `0.08...0.92` with at least `0.24` travel span.
public func nextComposerPatrolLeg(
    from currentFraction: Double,
    unitSamplePosition: Double,
    unitSamplePause: Double
) -> ComposerPatrolLeg {
    let minX = 0.08
    let maxX = 0.92
    let clampedCurrent = min(max(currentFraction, minX), maxX)
    let uPos = min(max(unitSamplePosition, 0.0), 1.0)
    let uPause = min(max(unitSamplePause, 0.0), 1.0)

    var target = minX + uPos * (maxX - minX)
    if abs(target - clampedCurrent) < 0.24 {
        target = clampedCurrent < 0.5
            ? min(maxX, clampedCurrent + 0.34 + uPos * 0.28)
            : max(minX, clampedCurrent - 0.34 - uPos * 0.28)
    }

    let distance = abs(target - clampedCurrent)
    return ComposerPatrolLeg(
        targetFraction: target,
        facingRight: target >= clampedCurrent,
        travelSeconds: max(1.1, min(4.2, 0.9 + distance * 3.8)),
        pauseSeconds: 1.2 + uPause * 1.8
    )
}

/// Horizontal fraction along the composer's top edge while peeking at typed text.
public func composerPeekFraction(draftLength: Int) -> Double {
    let clamped = min(max(draftLength, 0), 80)
    return 0.16 + (Double(clamped) / 80.0) * 0.62
}
