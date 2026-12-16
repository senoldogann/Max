#if os(iOS)
    import SwiftUI
    import UIKit

    /// Where a horizontal pan is: where it started across the window, how
    /// far it has moved and how fast, in the window's points.
    public struct HorizontalPanUpdate: Equatable, Sendable {
        public let startX: CGFloat
        public let translation: CGSize
        public let velocity: CGSize
    }

    /// A sideways pan on scroll view content that never holds up the
    /// scroll (task 790). A SwiftUI `DragGesture` on the rows of a scroll
    /// view competes with its pan from iOS 18, so vertical scrolling
    /// barely starts; this UIKit pan instead asks `begins` once, when the
    /// finger first moves, with where it started and its velocity. A pan
    /// `begins` refuses fails at once and leaves the touch to the scroll
    /// view; one it accepts runs alongside the other recognizers, so the
    /// long-press menu keeps working.
    public struct HorizontalPan: UIGestureRecognizerRepresentable {
        let begins: @MainActor (_ startX: CGFloat, _ velocity: CGSize) -> Bool
        let onChange: @MainActor (HorizontalPanUpdate) -> Void
        /// The finger lifted or the pan was cancelled.
        let onEnd: @MainActor (HorizontalPanUpdate) -> Void

        public init(
            begins: @escaping @MainActor (_ startX: CGFloat, _ velocity: CGSize) -> Bool,
            onChange: @escaping @MainActor (HorizontalPanUpdate) -> Void,
            onEnd: @escaping @MainActor (HorizontalPanUpdate) -> Void
        ) {
            self.begins = begins
            self.onChange = onChange
            self.onEnd = onEnd
        }

        public func makeCoordinator(converter: CoordinateSpaceConverter) -> Coordinator {
            Coordinator(begins: begins)
        }

        public func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
            let pan = UIPanGestureRecognizer()
            pan.delegate = context.coordinator
            return pan
        }

        public func updateUIGestureRecognizer(_ recognizer: UIPanGestureRecognizer, context: Context) {
            context.coordinator.begins = begins
        }

        public func handleUIGestureRecognizerAction(
            _ recognizer: UIPanGestureRecognizer, context: Context
        ) {
            let update = horizontalPanUpdate(recognizer)
            switch recognizer.state {
            case .began, .changed:
                onChange(update)
            case .ended, .cancelled, .failed:
                onEnd(update)
            case .possible:
                break
            @unknown default:
                onEnd(update)
            }
        }

        /// The pan's delegate: the begin decision, and room for the
        /// scroll and the long-press menu beside an accepted pan.
        @MainActor
        public final class Coordinator: NSObject, UIGestureRecognizerDelegate {
            var begins: @MainActor (_ startX: CGFloat, _ velocity: CGSize) -> Bool

            init(begins: @escaping @MainActor (_ startX: CGFloat, _ velocity: CGSize) -> Bool) {
                self.begins = begins
            }

            public func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
                guard let pan = recognizer as? UIPanGestureRecognizer else { return false }
                let update = horizontalPanUpdate(pan)
                return begins(update.startX, update.velocity)
            }

            public func gestureRecognizer(
                _ recognizer: UIGestureRecognizer,
                shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
            ) -> Bool {
                true
            }
        }
    }

    /// A pan's state in window coordinates (`nil` view).
    @MainActor
    private func horizontalPanUpdate(_ pan: UIPanGestureRecognizer) -> HorizontalPanUpdate {
        let location = pan.location(in: nil)
        let translation = pan.translation(in: nil)
        let velocity = pan.velocity(in: nil)
        return HorizontalPanUpdate(
            startX: location.x - translation.x,
            translation: CGSize(width: translation.x, height: translation.y),
            velocity: CGSize(width: velocity.x, height: velocity.y)
        )
    }
#endif
