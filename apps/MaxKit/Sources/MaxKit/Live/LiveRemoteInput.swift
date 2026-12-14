import CoreGraphics
import Foundation

/// One thing the owner does to a held run's page from the live view
///, mirroring `engine/src/maxd/live/remote_input.py`, ported
/// from Dot's `remote_input.py` (c72dfdb3e). Each place is a fraction of
/// the picture, from its left or top edge (0) to its right or bottom
/// edge (1), so the cast's scaling and Chrome's zoom do not move it.
/// The engine accepts these only from the connection that holds the
/// run, behind the `live_remote_input` feature, and keeps nothing of
/// what is typed: only counts. The Mac and iPhone live views both send
/// this same encoding.
public enum LiveInputEvent: Sendable, Equatable {
    case move(x: Double, y: Double)
    case down(x: Double, y: Double, button: LiveInputButton, clicks: Int)
    case up(x: Double, y: Double, button: LiveInputButton, clicks: Int)
    /// One wheel event, in CSS pixels either way.
    case wheel(x: Double, y: Double, deltaX: Double, deltaY: Double)
    /// A key or a chord as the engine names them: up to four modifiers,
    /// then one printable character or a named key ("Enter",
    /// "Backspace", "ArrowLeft", "F5", "Shift+Tab", "Meta+a").
    case key(String)
    /// Text to insert as typed, for example from the software keyboard.
    case text(String)

    /// The event as the JSON object the engine parses.
    var fields: [String: Any] {
        switch self {
        case .move(let x, let y):
            return ["kind": "move", "x": x, "y": y]
        case .down(let x, let y, let button, let clicks):
            return [
                "kind": "down", "x": x, "y": y,
                "button": button.rawValue, "clicks": clicks,
            ]
        case .up(let x, let y, let button, let clicks):
            return [
                "kind": "up", "x": x, "y": y,
                "button": button.rawValue, "clicks": clicks,
            ]
        case .wheel(let x, let y, let deltaX, let deltaY):
            return ["kind": "wheel", "x": x, "y": y, "dx": deltaX, "dy": deltaY]
        case .key(let key):
            return ["kind": "key", "key": key]
        case .text(let text):
            return ["kind": "text", "text": text]
        }
    }
}

/// A pointer button the live view can press.
public enum LiveInputButton: String, Sendable, Equatable {
    case left
    case right
}

/// The most events one input message carries; longer runs of events
/// (a drag's moves, fast typing) travel as consecutive batches.
public let liveInputBatchLimit = 64

/// `events` split into batches the engine accepts, in order. An empty
/// run stays empty: no batch is sent for no input.
public func liveInputBatches(_ events: [LiveInputEvent]) -> [[LiveInputEvent]] {
    stride(from: 0, to: events.count, by: liveInputBatchLimit).map {
        Array(events[$0..<min($0 + liveInputBatchLimit, events.count)])
    }
}

/// Where `point` falls in the picture shown in `rect`, as fractions of
/// its width and height. A point in the letterbox beside a scaled-to-fit
/// picture clamps to the nearest edge, so a tap just outside still lands
/// on the page's edge rather than nowhere. Nil for an empty rect.
public func liveInputFraction(
    of point: CGPoint, in rect: CGRect
) -> (x: Double, y: Double)? {
    guard rect.width > 0, rect.height > 0 else { return nil }
    let x = min(max((point.x - rect.minX) / rect.width, 0), 1)
    let y = min(max((point.y - rect.minY) / rect.height, 0), 1)
    return (Double(x), Double(y))
}
