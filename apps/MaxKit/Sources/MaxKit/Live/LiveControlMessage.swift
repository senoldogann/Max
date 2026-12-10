import Foundation

/// One message the app sends on the live-view WebSocket, mirroring
/// `parse_control` in `engine/src/maxd/live/control.py`. The device token
/// travels separately as the first message; it is never a control message.
public enum LiveControlMessage: Sendable, Equatable {
    case watchBrowser(maxWidth: Int, maxHeight: Int)
    case watchDesktop(maxWidth: Int, maxHeight: Int)
    case requestKeyFrame
    /// Cumulative flow-control ACK: the sequence of the newest desktop
    /// frame handed to the decoder. The host keeps at most five frames
    /// unacknowledged, so this must keep moving while frames arrive, and
    /// it must never name a sequence the host has not sent or go backwards.
    case desktopAck(sequence: UInt64)
    case stop

    /// The message as the JSON text the engine parses. Keys are sorted so
    /// the encoding is exact and testable.
    public func encoded() throws -> String {
        let fields: [String: Any]
        switch self {
        case .watchBrowser(let maxWidth, let maxHeight):
            fields = ["watch": "browser", "max_width": maxWidth, "max_height": maxHeight]
        case .watchDesktop(let maxWidth, let maxHeight):
            fields = ["watch": "desktop", "max_width": maxWidth, "max_height": maxHeight]
        case .requestKeyFrame:
            fields = ["request_key_frame": true]
        case .desktopAck(let sequence):
            fields = ["desktop_ack": NSNumber(value: sequence)]
        case .stop:
            fields = ["stop": true]
        }
        let data = try JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys])
        guard let text = String(data: data, encoding: .utf8) else {
            throw LiveClientError.invalidMessage("could not encode the live view message")
        }
        return text
    }
}
