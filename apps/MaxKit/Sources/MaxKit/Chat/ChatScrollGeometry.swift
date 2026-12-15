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

/// The transcript's last view, after the rows: what every scroll to the
/// bottom aims at. It sits outside the lazy stack, so its frame is always
/// the real end of the content, and it spans the scroll view's full width,
/// so a scroll that centers it never moves the content sideways.
struct ChatTranscriptEndMarker: View {
    static let id = "chat-transcript-end"

    var body: some View {
        Color.clear
            .frame(maxWidth: .infinity)
            .frame(height: 1)
            .accessibilityHidden(true)
            .id(Self.id)
    }
}

extension ChatScrollSizeChangeAnchor {
    var unitPoint: UnitPoint {
        switch self {
        case .bottom: .bottom
        case .top: .top
        }
    }
}

/// What the transcript's scroll callbacks remember between calls: the
/// state the pure functions in `ChatScrollFollow.swift` decide, the phase,
/// the drag, the newest geometry, and a scroll to the end waiting for the
/// next main-actor turn. A plain reference the view holds in `@State` and
/// never observes, so writing it from a geometry or phase callback never
/// invalidates the view: the callbacks re-ran the transcript's body on
/// every layout pass, which froze the app.
@MainActor
final class ChatScrollTracker {
    var state = chatScrollStateAtEnd
    var motion: ChatScrollMotion = .idle
    var drag: ChatScrollDrag?
    var metrics: ChatScrollMetrics?
    /// The newest geometry seen at rest: the last frame before the owner's
    /// finger came down, so a drag never starts inside the keyboard's fall.
    var restMetrics: ChatScrollMetrics?
    /// A scroll to the end asked for by a callback, run on the next turn.
    var scrollPending = false
    /// A turn is already scheduled to run the pending work.
    var turnScheduled = false
    /// The reply whose parts the transcript is following to their tops
    /// as they arrive, until the owner scrolls or jumps to the end.
    var partScrollMessageID: UUID?
}
