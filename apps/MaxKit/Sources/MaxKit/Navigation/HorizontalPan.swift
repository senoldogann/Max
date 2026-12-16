import Foundation

/// Where a horizontal pan is: where it started across the window, how
/// far it has moved and how fast, in the window's points.
public struct HorizontalPanUpdate: Equatable, Sendable {
    public let startX: CGFloat
    public let translation: CGSize
    public let velocity: CGSize

    public init(startX: CGFloat, translation: CGSize, velocity: CGSize) {
        self.startX = startX
        self.translation = translation
        self.velocity = velocity
    }
}

#if os(iOS)
    import SwiftUI
    import UIKit

    /// Unlike checking direction inside SwiftUI's DragGesture.onChanged,
    /// refusing the pan before it begins leaves vertical movement to
    /// the scroll view (task 790).
    public struct HorizontalPan: UIGestureRecognizerRepresentable {
        let begins: @MainActor (_ sample: HorizontalPanUpdate) -> Bool
        let onChange: @MainActor (HorizontalPanUpdate) -> Void
        /// The final sample on release, or nil if UIKit cancelled the swipe.
        let onEnd: @MainActor (HorizontalPanUpdate?) -> Void

        public init(
            begins: @escaping @MainActor (_ sample: HorizontalPanUpdate) -> Bool,
            onChange: @escaping @MainActor (HorizontalPanUpdate) -> Void,
            onEnd: @escaping @MainActor (HorizontalPanUpdate?) -> Void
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
            pan.maximumNumberOfTouches = 1
            pan.delegate = context.coordinator
            return pan
        }

        public func updateUIGestureRecognizer(_ recognizer: UIPanGestureRecognizer, context: Context) {
            context.coordinator.begins = begins
        }

        public func handleUIGestureRecognizerAction(
            _ recognizer: UIPanGestureRecognizer, context: Context
        ) {
            let coordinator = context.coordinator
            switch recognizer.state {
            case .began, .changed:
                coordinator.tracking = true
                onChange(coordinator.sample(recognizer))
            case .possible:
                break
            default:
                // A failed begin is not a swipe: do not suppress a row tap.
                guard coordinator.tracking else { return }
                coordinator.tracking = false
                onEnd(recognizer.state == .ended ? coordinator.sample(recognizer) : nil)
            }
        }

        /// Choose one pan without taking the long-press menu's gesture.
        @MainActor
        public final class Coordinator: NSObject, UIGestureRecognizerDelegate {
            var begins: @MainActor (_ sample: HorizontalPanUpdate) -> Bool

            init(begins: @escaping @MainActor (_ sample: HorizontalPanUpdate) -> Bool) {
                self.begins = begins
            }

            fileprivate var tracking = false
            private var startX: CGFloat = 0

            // Record the actual touch-down in window points, before the
            // finger can cross the back gesture's edge strip.
            public func gestureRecognizer(
                _ recognizer: UIGestureRecognizer, shouldReceive touch: UITouch
            ) -> Bool {
                guard recognizer.numberOfTouches == 0 else { return false }
                // A carousel under the finger owns its own swipe.
                var view = touch.view
                while let child = view {
                    if let scroll = child as? UIScrollView, scroll.contentSize.width > scroll.bounds.width {
                        return false
                    }
                    if child === recognizer.view { break }
                    view = child.superview
                }
                startX = touch.location(in: nil).x
                return true
            }

            public func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
                guard let pan = recognizer as? UIPanGestureRecognizer else { return false }
                return begins(sample(pan))
            }

            fileprivate func sample(_ pan: UIPanGestureRecognizer) -> HorizontalPanUpdate {
                let translation = pan.translation(in: nil)
                let velocity = pan.velocity(in: nil)
                return HorizontalPanUpdate(
                    startX: startX,
                    translation: CGSize(width: translation.x, height: translation.y),
                    velocity: CGSize(width: velocity.x, height: velocity.y)
                )
            }

            public func gestureRecognizer(
                _ recognizer: UIGestureRecognizer,
                shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
            ) -> Bool {
                !(other is UIPanGestureRecognizer)
            }
        }
    }
#endif
