import AVFoundation
import os
import Speech

/// Microphone capture for dictation: an audio engine tap converts buffers into the
/// analyzer's format and feeds the analyzer's input stream.
///
/// A separate object so the tap closure never touches MainActor state: the engine calls it
/// on a real-time audio thread. The conversion runs on that thread only.
///
/// `AnalyzerInputConverter` would do this in one call, but it is only available in
/// macOS 27 / iOS 27 and our minimum is 26, so the conversion is done by hand with
/// `AVAudioConverter`, the way Apple's SpeechAnalyzer sample does it with its small
/// BufferConverter.
final class DictationAudioFeed: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "DictationAudioFeed")
    private var converter: AVAudioConverter?
    private var outputFormat: AVAudioFormat?
    private var continuation: AsyncStream<AnalyzerInput>.Continuation?

    /// Starts the engine and returns the input sequence the analyzer reads.
    func start(format: AVAudioFormat) throws -> AsyncStream<AnalyzerInput> {
        let inputNode = engine.inputNode
        let inputFormat = inputNode.outputFormat(forBus: 0)
        guard let converter = AVAudioConverter(from: inputFormat, to: format) else {
            throw DictationAudioFeedError.converterUnavailable
        }
        self.converter = converter
        self.outputFormat = format
        let (stream, continuation) = AsyncStream.makeStream(of: AnalyzerInput.self)
        self.continuation = continuation
        #if os(iOS)
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.record, mode: .measurement)
        try session.setActive(true)
        #endif
        inputNode.installTap(onBus: 0, bufferSize: 4096, format: inputFormat) {
            [weak self] buffer, _ in
            self?.feed(buffer: buffer)
        }
        engine.prepare()
        do {
            try engine.start()
        } catch {
            inputNode.removeTap(onBus: 0)
            continuation.finish()
            self.continuation = nil
            self.converter = nil
            self.outputFormat = nil
            throw error
        }
        return stream
    }

    /// Stops the engine and ends the input stream. The analyzer finalizes from what
    /// it already has; `AVAudioConverter` holds no flushable tail.
    func stop() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        #if os(iOS)
        try? AVAudioSession.sharedInstance().setActive(false)
        #endif
        continuation?.finish()
        continuation = nil
        converter = nil
        outputFormat = nil
    }

    private func feed(buffer: AVAudioPCMBuffer) {
        guard let converter, let outputFormat, let continuation else { return }
        guard let converted = convert(buffer: buffer, with: converter, to: outputFormat) else { return }
        continuation.yield(AnalyzerInput(buffer: converted))
    }

    /// Converts one tap buffer into the analyzer's format. A buffer that cannot convert
    /// is dropped and logged; the rest of the stream continues.
    private func convert(
        buffer: AVAudioPCMBuffer,
        with converter: AVAudioConverter,
        to outputFormat: AVAudioFormat
    ) -> AVAudioPCMBuffer? {
        let ratio = outputFormat.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(ceil(Double(buffer.frameLength) * ratio)) + 16
        guard let output = AVAudioPCMBuffer(pcmFormat: outputFormat, frameCapacity: capacity) else {
            logger.error("Dictation could not allocate an audio output buffer")
            return nil
        }
        var input: AVAudioPCMBuffer? = buffer
        var error: NSError?
        let status = converter.convert(to: output, error: &error) { _, outStatus in
            if let supplied = input {
                outStatus.pointee = .haveData
                input = nil
                return supplied
            }
            outStatus.pointee = .noDataNow
            return nil
        }
        if status == .error {
            logger.error(
                "Dictation audio conversion failed: \(error?.localizedDescription ?? "unknown error", privacy: .public)"
            )
            return nil
        }
        guard output.frameLength > 0 else { return nil }
        return output
    }
}

/// Why the feed could not start.
enum DictationAudioFeedError: Error {
    case converterUnavailable
}

extension DictationAudioFeedError: LocalizedError {
    var errorDescription: String? {
        String(localized: "Max could not convert the microphone audio into the format the dictation model needs.", table: "Dictation", bundle: .module)
    }
}
