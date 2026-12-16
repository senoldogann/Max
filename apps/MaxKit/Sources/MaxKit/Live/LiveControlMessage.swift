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
    /// Take control of one run for the owner. With
    /// `finishStep` the owner finishes the current step themselves in
    /// the live view; handing back lets the run continue from the page
    /// as they left it. The engine answers who holds the run now.
    case takeControl(runID: String, finishStep: Bool)
    /// Hand one run back to the agent.
    case handBack(runID: String)
    /// One batch of the owner's pointer, wheel and key events for a
    /// held run's page, at most `liveInputBatchLimit` events. Accepted
    /// only from the connection that holds the run, behind the
    /// `live_remote_input` feature; success is silent.
    case input(runID: String, events: [LiveInputEvent])
    /// This app came to the foreground, or left it (task 884). The
    /// engine expires a foreground report after 90 seconds, so the
    /// reporter repeats it while the app stays in the foreground;
    /// while any client reports foreground, a push that does not
    /// need the owner's answer is not sent at all.
    case presence(foreground: Bool)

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
        case .takeControl(let runID, let finishStep):
            fields = finishStep
                ? ["control": "owner", "run_id": runID, "finish_step": true]
                : ["control": "owner", "run_id": runID]
        case .handBack(let runID):
            fields = ["control": "agent", "run_id": runID]
        case .input(let runID, let events):
            fields = ["input": events.map(\.fields), "run_id": runID]
        case .presence(let foreground):
            fields = ["presence": foreground ? "foreground" : "background"]
        }
        let data = try JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys])
        guard let text = String(data: data, encoding: .utf8) else {
            throw LiveClientError.invalidMessage("could not encode the live view message")
        }
        return text
    }
}
