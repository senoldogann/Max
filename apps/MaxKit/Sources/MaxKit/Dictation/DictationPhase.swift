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

/// The one dictation a `Dictation` runs, from the first tap to the final text. The id
/// names that dictation, so work begun for it never acts on a later one.
enum DictationPhase {
    case idle
    case starting(UUID)
    case downloading(UUID)
    case recording(DictationCapture)
    case finishing(UUID)
}

/// A running capture and the task that folds its pieces into the transcript.
struct DictationCapture {
    let id: UUID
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

/// The dictation a start is still running for: the id while starting or downloading.
func startingDictationID(of phase: DictationPhase) -> UUID? {
    switch phase {
    case .starting(let id), .downloading(let id): id
    case .idle, .recording, .finishing: nil
    }
}

/// The dictation whose capture is live: the id while recording or finishing.
func capturingDictationID(of phase: DictationPhase) -> UUID? {
    switch phase {
    case .recording(let capture): capture.id
    case .finishing(let id): id
    case .idle, .starting, .downloading: nil
    }
}
