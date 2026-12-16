import CoreGraphics

/// A cursor in page fractions, independent of where the finger first lands.
struct LiveTrackpadPointer {
    var position = CGPoint(x: 0.5, y: 0.5)

    mutating func limit(to visible: CGRect) {
        guard !visible.isEmpty else { return }
        position.x = min(max(position.x, visible.minX), visible.maxX)
        position.y = min(max(position.y, visible.minY), visible.maxY)
    }

    mutating func move(
        by points: CGSize, picture: CGSize, visible: CGRect
    ) -> LiveInputEvent? {
        guard picture.width > 0, picture.height > 0, !visible.isEmpty else { return nil }
        limit(to: visible)
        let before = position
        position.x += points.width / picture.width
        position.y += points.height / picture.height
        limit(to: visible)
        guard before != position else { return nil }
        return .move(x: Double(position.x), y: Double(position.y))
    }

    var tap: [LiveInputEvent] {
        liveTapEvents(x: Double(position.x), y: Double(position.y))
    }
}
