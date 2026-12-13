import Foundation

/// One piece of recognized text. A final piece is kept; a volatile piece stands for the
/// tail until the next piece replaces it.
struct DictationPiece: Equatable, Sendable {
    let text: String
    let isFinal: Bool
}

/// The microphone, the on-device model and the recognizer that `Dictation` drives.
/// The live adapter is `SpeechDictationCapturing`; tests pass a fake, so the dictation
/// phases run without a microphone.
@MainActor
protocol DictationCapturing {
    /// Asks for the microphone at first use. False when the owner denied it.
    func requestMicrophone() async -> Bool
    /// True when the locale's dictation model is installed.
    func isModelInstalled(locale: Locale) async -> Bool
    /// Downloads and installs the locale's dictation model. Throws a `DictationError`.
    func installModel(locale: Locale) async throws
    /// Starts the microphone and the recognizer for the locale. Throws a `DictationError`.
    func beginCapture(locale: Locale) async throws -> any DictationCaptureSession
}

/// One running capture: the microphone feeding a recognizer.
@MainActor
protocol DictationCaptureSession: AnyObject {
    /// The recognized pieces, in order. The stream ends once `finish()` returned or
    /// `cancel()` ran.
    var pieces: AsyncThrowingStream<DictationPiece, any Error> { get }
    /// Stops the microphone and finalizes the recognizer, so the last pieces arrive.
    func finish() async throws
    /// Stops the microphone, drops the recognition and ends `pieces` at once. `Dictation`
    /// calls it when `finish()` throws, so a failed finish cannot leave the stream open.
    func cancel()
}
