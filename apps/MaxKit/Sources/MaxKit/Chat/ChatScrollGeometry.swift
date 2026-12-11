import SwiftUI

/// The SwiftUI side of the transcript's scroll decisions in `ChatScrollAnchor.swift`:
/// the geometry and the phase, copied into plain values.
extension ChatScrollMetrics {
    /// The geometry's numbers, copied as SwiftUI reports them.
    init(_ geometry: ScrollGeometry) {
        self.init(
            contentOffsetY: Double(geometry.contentOffset.y),
            containerHeight: Double(geometry.containerSize.height),
            contentHeight: Double(geometry.contentSize.height),
            topInset: Double(geometry.contentInsets.top),
            bottomInset: Double(geometry.contentInsets.bottom)
        )
    }
}

extension ChatScrollMotion {
    /// The owner's drag, fling or wheel, or a scroll animating on its own.
    init(_ phase: ScrollPhase) {
        switch phase {
        case .idle: self = .idle
        case .tracking, .interacting, .decelerating: self = .owner
        case .animating: self = .animating
        @unknown default: self = .animating
        }
    }
}
