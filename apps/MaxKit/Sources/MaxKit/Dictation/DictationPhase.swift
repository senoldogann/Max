import Foundation

/// Where dictation stands, as the screen shows it. The composer offers the mic while
/// idle and stop while recording, and takes no tap while a start or a finish runs.
public enum DictationState: Equatable, Sendable {
    case idle
    /// Asking for the microphone, checking the model, or starting the microphone.
    case starting
    case downloading
    case recording
    /// The microphone stopped; the recognizer is finalizing the last words.
    case finishing
}

/// The one dictation a `Dictation` runs, from the first tap to the final text. The
/// recording and the finishing carry their capture, so a cancel in either phase stops
/// the microphone; the other phases need nothing more, since a start runs only from
/// idle and a stop only from recording.
enum DictationPhase {
    case idle
    case starting
    case downloading
    case recording(DictationCapture)
    case finishing(DictationCapture)
}

/// A running capture and the task that folds its pieces into the transcript.
struct DictationCapture {
    let session: any DictationCaptureSession
    let resultsTask: Task<Void, Never>
}

/// The screen's view of a phase.
func dictationState(of phase: DictationPhase) -> DictationState {
    switch phase {
    case .idle: .idle
    case .starting: .starting
    case .downloading: .downloading
    case .recording: .recording
    case .finishing: .finishing
    }
}
