import SwiftUI

#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// The transparent layer over the live picture while the owner holds the
/// run: pointer, scroll and keyboard on the Mac; tap, drag and two-finger
/// scroll on the iPhone. It only turns gestures into events (the mapping
/// is `LiveInputCapture.swift`); the view model decides whether they may
/// travel, and only installs this layer while the owner holds the run.
struct LiveInputCaptureView: View {
    let onEvents: @MainActor ([LiveInputEvent]) -> Void

    var body: some View {
        LiveInputCaptureRepresentable(onEvents: onEvents)
    }
}

#if os(macOS)
private struct LiveInputCaptureRepresentable: NSViewRepresentable {
    let onEvents: @MainActor ([LiveInputEvent]) -> Void

    func makeNSView(context: Context) -> LiveInputCaptureNSView {
        let view = LiveInputCaptureNSView()
        view.onEvents = onEvents
        return view
    }

    func updateNSView(_ view: LiveInputCaptureNSView, context: Context) {
        view.onEvents = onEvents
    }
}

/// The Mac capture: mouse buttons with their click counts, hover moves,
/// the scroll wheel and the keyboard, while it is first responder. Menu
/// shortcuts still win, as AppKit offers them to the menu first.
private final class LiveInputCaptureNSView: NSView {
    var onEvents: @MainActor ([LiveInputEvent]) -> Void = { _ in }
    private var drag = LiveDragCapture()
    private var rightDrag = LiveDragCapture(button: .right)

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        setAccessibilityElement(true)
        setAccessibilityLabel(String(localized: localized("Live page input", table: "Live")))
        setAccessibilityIdentifier("live-input-capture")
        // Taking control means typing into the page: start focused.
        window?.makeFirstResponder(self)
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        for area in trackingAreas {
            removeTrackingArea(area)
        }
        addTrackingArea(
            NSTrackingArea(
                rect: bounds,
                options: [.mouseMoved, .activeInKeyWindow, .inVisibleRect],
                owner: self
            )
        )
    }

    private func fraction(of event: NSEvent) -> (x: Double, y: Double)? {
        liveInputFraction(of: convert(event.locationInWindow, from: nil), in: bounds)
    }

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        guard let place = fraction(of: event) else { return }
        drag = LiveDragCapture(clicks: min(max(event.clickCount, 1), 3))
        onEvents(drag.begin(x: place.x, y: place.y))
    }

    override func mouseDragged(with event: NSEvent) {
        guard let place = fraction(of: event) else { return }
        onEvents(drag.move(x: place.x, y: place.y))
    }

    override func mouseUp(with event: NSEvent) {
        guard let place = fraction(of: event) else { return }
        onEvents(drag.end(x: place.x, y: place.y))
    }

    override func rightMouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        guard let place = fraction(of: event) else { return }
        rightDrag = LiveDragCapture(button: .right, clicks: min(max(event.clickCount, 1), 3))
        onEvents(rightDrag.begin(x: place.x, y: place.y))
    }

    override func rightMouseDragged(with event: NSEvent) {
        guard let place = fraction(of: event) else { return }
        onEvents(rightDrag.move(x: place.x, y: place.y))
    }

    override func rightMouseUp(with event: NSEvent) {
        guard let place = fraction(of: event) else { return }
        onEvents(rightDrag.end(x: place.x, y: place.y))
    }

    override func mouseMoved(with event: NSEvent) {
        guard let place = fraction(of: event) else { return }
        onEvents([.move(x: place.x, y: place.y)])
    }

    override func scrollWheel(with event: NSEvent) {
        guard let place = fraction(of: event) else { return }
        // AppKit counts scrolling up as positive; the page counts
        // scrolling down as positive. A line scroll is about 40 pixels.
        let scale = event.hasPreciseScrollingDeltas ? 1.0 : 40.0
        if let wheel = liveWheelEvent(
            x: place.x, y: place.y,
            deltaX: -event.scrollingDeltaX * scale,
            deltaY: -event.scrollingDeltaY * scale
        ) {
            onEvents([wheel])
        }
    }

    override func keyDown(with event: NSEvent) {
        var modifiers: LiveKeyModifiers = []
        if event.modifierFlags.contains(.shift) { modifiers.insert(.shift) }
        if event.modifierFlags.contains(.control) { modifiers.insert(.control) }
        if event.modifierFlags.contains(.option) { modifiers.insert(.alt) }
        if event.modifierFlags.contains(.command) { modifiers.insert(.meta) }
        // A press with no page meaning is swallowed, not beeped: the
        // owner is typing into the page, not into this app.
        if let input = liveKeyEvent(
            characters: event.characters ?? "",
            ignoringModifiers: event.charactersIgnoringModifiers ?? "",
            keyCode: event.keyCode,
            modifiers: modifiers
        ) {
            onEvents([input])
        }
    }
}
#else
private struct LiveInputCaptureRepresentable: UIViewRepresentable {
    let onEvents: @MainActor ([LiveInputEvent]) -> Void

    func makeUIView(context: Context) -> LiveInputCaptureUIView {
        let view = LiveInputCaptureUIView()
        view.onEvents = onEvents
        return view
    }

    func updateUIView(_ view: LiveInputCaptureUIView, context: Context) {
        view.onEvents = onEvents
    }

    static func dismantleUIView(_ view: LiveInputCaptureUIView, coordinator: ()) {
        view.releaseDrag()
    }
}

/// The iPhone capture: one finger taps or drags on the page, two fingers
/// scroll it. A touch only becomes a press once it has moved, so a tap
/// is one click and never a press the page saw early.
private final class LiveInputCaptureUIView: UIView {
    var onEvents: @MainActor ([LiveInputEvent]) -> Void = { _ in }
    private var drag = LiveDragCapture()
    private var touchStart: CGPoint?
    private var lastPoint: CGPoint?
    private var scrollCentroid: CGPoint?
    private var scrolling = false

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        isMultipleTouchEnabled = true
        isAccessibilityElement = true
        accessibilityIdentifier = "live-input-capture"
        accessibilityLabel = String(localized: localized("Live page input", table: "Live"))
        accessibilityTraits = .allowsDirectInteraction
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    private func fraction(of point: CGPoint) -> (x: Double, y: Double)? {
        liveInputFraction(of: point, in: bounds)
    }

    private func centroid(of touches: Set<UITouch>) -> CGPoint? {
        guard !touches.isEmpty else { return nil }
        let points = touches.map { $0.location(in: self) }
        return CGPoint(
            x: points.reduce(0) { $0 + $1.x } / CGFloat(points.count),
            y: points.reduce(0) { $0 + $1.y } / CGFloat(points.count)
        )
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        let all = event?.allTouches ?? touches
        if all.count >= 2 {
            // The second finger turns the gesture into a scroll: let go
            // of any press first, so the page is not left holding it.
            if drag.isDown, let lastPoint, let place = fraction(of: lastPoint) {
                onEvents(drag.end(x: place.x, y: place.y))
            }
            touchStart = nil
            scrolling = true
            scrollCentroid = centroid(of: all)
        } else if let touch = touches.first {
            touchStart = touch.location(in: self)
            lastPoint = touchStart
            drag = LiveDragCapture()
        }
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        let all = event?.allTouches ?? touches
        if all.count >= 2 {
            guard let center = centroid(of: all) else { return }
            defer { scrollCentroid = center }
            guard let last = scrollCentroid, let place = fraction(of: center),
                let wheel = liveWheelEvent(
                    x: place.x, y: place.y,
                    deltaX: Double(last.x - center.x),
                    deltaY: Double(last.y - center.y)
                )
            else { return }
            onEvents([wheel])
            return
        }
        guard let touch = touches.first else { return }
        let point = touch.location(in: self)
        lastPoint = point
        guard let place = fraction(of: point) else { return }
        if drag.isDown {
            onEvents(drag.move(x: place.x, y: place.y))
        } else if let start = touchStart,
            hypot(point.x - start.x, point.y - start.y) > 10,
            let startPlace = fraction(of: start)
        {
            onEvents(drag.begin(x: startPlace.x, y: startPlace.y))
            onEvents(drag.move(x: place.x, y: place.y))
        }
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        let remaining = (event?.allTouches ?? []).subtracting(touches)
        if scrolling {
            // The fingers leaving after a scroll are not a tap.
            if remaining.isEmpty {
                scrolling = false
                scrollCentroid = nil
                touchStart = nil
                lastPoint = nil
            } else {
                scrollCentroid = centroid(of: remaining)
            }
            return
        }
        guard let touch = touches.first else { return }
        let point = touch.location(in: self)
        if let place = fraction(of: point) {
            onEvents(
                drag.isDown
                    ? drag.end(x: place.x, y: place.y)
                    : liveTapEvents(x: place.x, y: place.y)
            )
        }
        touchStart = nil
        lastPoint = nil
    }

    func releaseDrag() {
        if drag.isDown, let lastPoint, let place = fraction(of: lastPoint) {
            onEvents(drag.end(x: place.x, y: place.y))
        }
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        releaseDrag()
        touchStart = nil
        lastPoint = nil
        scrollCentroid = nil
        scrolling = false
    }
}
#endif
