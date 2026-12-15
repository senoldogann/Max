#if os(iOS)
import SwiftUI
import UIKit

private struct LiveVisiblePageKey: EnvironmentKey {
    static let defaultValue = CGRect(x: 0, y: 0, width: 1, height: 1)
}

extension EnvironmentValues {
    var liveVisiblePage: CGRect {
        get { self[LiveVisiblePageKey.self] }
        set { self[LiveVisiblePageKey.self] = newValue }
    }
}

/// Relative iPhone input for the owner-held full-screen browser only.
struct LiveTrackpadView: UIViewRepresentable {
    @Environment(\.liveVisiblePage) private var visiblePage
    let onEvents: @MainActor ([LiveInputEvent]) -> Void

    func makeUIView(context: Context) -> TrackpadUIView {
        let view = TrackpadUIView()
        updateUIView(view, context: context)
        return view
    }

    func updateUIView(_ view: TrackpadUIView, context: Context) {
        view.onEvents = onEvents
        view.visiblePage = visiblePage
    }
}

final class TrackpadUIView: UIView, UIGestureRecognizerDelegate {
    var onEvents: @MainActor ([LiveInputEvent]) -> Void = { _ in }
    var visiblePage = CGRect.zero {
        didSet {
            guard oldValue != visiblePage else { return }
            pointer.limit(to: visiblePage)
            positionCursor()
        }
    }

    private var pointer = LiveTrackpadPointer()
    private let cursor = CAShapeLayer()

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        isMultipleTouchEnabled = true
        isAccessibilityElement = true
        accessibilityIdentifier = "live-trackpad"
        accessibilityLabel = String(localized: localized("Trackpad", table: "Live"))
        accessibilityTraits = .allowsDirectInteraction
        setupGestures()
        setupCursor()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        positionCursor()
    }

    private func setupGestures() {
        let move = UIPanGestureRecognizer(target: self, action: #selector(movePointer(_:)))
        move.maximumNumberOfTouches = 1
        move.delegate = self
        let scroll = UIPanGestureRecognizer(target: self, action: #selector(scrollPage(_:)))
        scroll.minimumNumberOfTouches = 2
        scroll.maximumNumberOfTouches = 2
        scroll.delegate = self
        let tap = UITapGestureRecognizer(target: self, action: #selector(tapPage))
        tap.require(toFail: move)
        tap.require(toFail: scroll)
        addGestureRecognizer(move)
        addGestureRecognizer(scroll)
        addGestureRecognizer(tap)
    }

    // One finger can already be moving when the second finger starts a scroll.
    // Let the two-finger pan recognize rather than inherit the earlier pan's lock.
    nonisolated func gestureRecognizer(
        _ gestureRecognizer: UIGestureRecognizer,
        shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
    ) -> Bool {
        gestureRecognizer is UIPanGestureRecognizer && other is UIPanGestureRecognizer
    }

    private func setupCursor() {
        let arrow = UIBezierPath()
        arrow.move(to: .zero)
        arrow.addLine(to: CGPoint(x: 0, y: 17))
        arrow.addLine(to: CGPoint(x: 5, y: 12))
        arrow.addLine(to: CGPoint(x: 9, y: 18))
        arrow.addLine(to: CGPoint(x: 12, y: 16))
        arrow.addLine(to: CGPoint(x: 8, y: 10))
        arrow.addLine(to: CGPoint(x: 16, y: 10))
        arrow.close()
        cursor.path = arrow.cgPath
        cursor.fillColor = UIColor.black.cgColor
        cursor.strokeColor = UIColor.white.cgColor
        cursor.lineWidth = 1.5
        cursor.lineJoin = .round
        cursor.anchorPoint = .zero
        cursor.bounds = CGRect(x: 0, y: 0, width: 18, height: 20)
        layer.addSublayer(cursor)
        positionCursor()
    }

    private func positionCursor() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        cursor.isHidden = visiblePage.isEmpty || bounds.isEmpty
        cursor.position = CGPoint(
            x: bounds.minX + pointer.position.x * bounds.width,
            y: bounds.minY + pointer.position.y * bounds.height
        )
        CATransaction.commit()
    }

    @objc private func movePointer(_ gesture: UIPanGestureRecognizer) {
        guard gesture.numberOfTouches == 1,
            gesture.state == .began || gesture.state == .changed
        else { return }
        let delta = gesture.translation(in: self)
        gesture.setTranslation(.zero, in: self)
        guard let event = pointer.move(
            by: CGSize(width: delta.x, height: delta.y), picture: bounds.size,
            visible: visiblePage
        ) else { return }
        positionCursor()
        onEvents([event])
    }

    @objc private func scrollPage(_ gesture: UIPanGestureRecognizer) {
        guard !visiblePage.isEmpty, !bounds.isEmpty,
            gesture.state == .began || gesture.state == .changed
        else { return }
        let delta = gesture.translation(in: self)
        gesture.setTranslation(.zero, in: self)
        if let event = liveWheelEvent(
            x: Double(pointer.position.x), y: Double(pointer.position.y),
            deltaX: Double(-delta.x), deltaY: Double(-delta.y)
        ) {
            onEvents([event])
        }
    }

    @objc private func tapPage() {
        guard !visiblePage.isEmpty, !bounds.isEmpty else { return }
        onEvents(pointer.tap)
    }
}
#endif
