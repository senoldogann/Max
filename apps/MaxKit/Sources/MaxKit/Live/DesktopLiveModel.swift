import AVFoundation
import CoreMedia
import Foundation
import os

/// The desktop stream's bench numbers go to the structured log, never to the owner's screen.
private let desktopLiveLogger = Logger(subsystem: "dev.senoldogan.max", category: "LiveDesktop")

/// Where one desktop stream's events come from: one watch, as a stream of
/// live events. `LiveClient` is the real one; a test hands in a stream it
/// drives itself, so stream ownership is checked without a socket.
public typealias LiveStreamConnector =
    @MainActor (LiveStreamKind, Int, Int) -> AsyncThrowingStream<LiveStreamEvent, Error>

/// The desktop live view's model: subscribes to maxd's desktop stream and
/// enqueues H.264 sample buffers on a display layer.
///
/// Capture runs only while the view is on screen: appearing starts the
/// stream, disappearing sends stop and closes the socket, which is what
/// ends capture on the engine when the last viewer leaves. A sequence gap,
/// a decode error, or a return from the background flushes the layer and
/// asks the engine for a fresh key frame; deltas before a key frame are
/// dropped, never shown.
@MainActor
@Observable
public final class DesktopLiveViewModel: Identifiable {
    public private(set) var errorMessage: String?
    /// The capture time of the newest enqueued frame, for the caption.
    public private(set) var latestFrameDate: Date?
    /// The socket dropped and the client is retrying: the caption says
    /// so instead of "Live" while the last frame stays on screen.
    public private(set) var isReconnecting = false
    /// Frames handed to the display layer since this model started; the
    /// rendered frame rate is measured from this against wall time.
    public private(set) var enqueuedFrameCount = 0
    /// Rendered fps over the last completed one-second window of
    /// enqueued frames; zero until then and after the stream stops.
    public private(set) var renderedFramesPerSecond: Double = 0
    /// Seconds from `start()` to the first enqueued key frame, if any.
    public private(set) var timeToFirstKeyFrame: TimeInterval?
    /// The size of the newest enqueued frame: the stream's aspect ratio. Nil until the first frame.
    public private(set) var streamSize: CGSize?

    /// The stream's width over its height; 16:10 until a frame says what the
    /// Mac's display is. The mini player sizes its desktop picture from it.
    var streamAspectRatio: CGFloat {
        guard let size = streamSize, size.height > 0 else { return 16 / 10 }
        return size.width / size.height
    }

    /// The layer the view hosts. Owned here so frames enqueue even while
    /// SwiftUI rebuilds the representable around it. One view hosts it at a
    /// time: the card gives it up while the full-screen viewer shows it.
    public let displayLayer = AVSampleBufferDisplayLayer()

    /// The views sharing this stream right now: the card and, over it, the
    /// full-screen viewer. One connection serves them all.
    public var viewerCount: Int { owners.count }

    /// Whether a stream is connected or connecting.
    public var isStreaming: Bool { streamTask != nil }

    private let client: any LiveStreamClient
    private let connector: LiveStreamConnector
    private let maxWidth: Int
    private let maxHeight: Int
    private var streamTask: Task<Void, Never>?
    /// One generation per stream: a stop cancels the task but does not wait
    /// for it, so an old task can still be winding down when the next stream
    /// starts. Its frames, its exit and its error must not touch the new one.
    private var streamGeneration = 0
    private var playback = DesktopPlaybackState()
    private var formatDescription: CMVideoFormatDescription?
    private var formatConfiguration: Data?
    /// The views that want the stream, so the card and the full-screen viewer
    /// never stop each other's stream while one of them is still on screen.
    private var owners = LiveStreamOwners()
    private var lastKeyFrameRequest: Date?
    /// The newest sequence ACKed on this connection. ACKs are cumulative
    /// and must never go backwards, so anything at or below this is not
    /// sent again; a fresh connection resets it.
    private var lastAckedSequence: UInt64?
    private var startedAt: Date?
    /// The open one-second frame-rate window and its starting count.
    private var frameRateWindowStart: Date?
    private var frameRateWindowStartCount = 0

    public convenience init(
        client: any LiveStreamClient,
        baseURL: URL,
        token: String,
        maxWidth: Int,
        maxHeight: Int
    ) {
        self.init(
            client: client,
            maxWidth: maxWidth,
            maxHeight: maxHeight,
            connector: { stream, width, height in
                client.connect(
                    baseURL: baseURL, token: token, stream: stream,
                    maxWidth: width, maxHeight: height,
                    reconnectPolicy: LiveReconnectPolicy()
                )
            }
        )
    }

    init(
        client: any LiveStreamClient,
        maxWidth: Int,
        maxHeight: Int,
        connector: @escaping LiveStreamConnector
    ) {
        self.client = client
        self.maxWidth = maxWidth
        self.maxHeight = maxHeight
        self.connector = connector
        displayLayer.videoGravity = .resizeAspect
        displayLayer.backgroundColor = CGColor(gray: 0, alpha: 1)
    }

    /// Starts the stream for one more viewer. The first viewer connects; a
    /// second one, the full-screen viewer over the card, shares that stream,
    /// and one that joins after the stream ended on its own starts it again.
    public func start() async {
        _ = owners.acquire()
        openStream()
    }

    /// Stops the stream for one viewer, and tells maxd to stop watching only
    /// when the last one leaves: closing the full-screen viewer leaves the
    /// card's stream running.
    public func stop() async {
        guard owners.release() else { return }
        await closeStream()
    }

    /// Opens the stream again after it failed, for the views that already own
    /// it; a stream that is running, or has no viewer left, is left alone.
    public func retry() async {
        guard owners.count > 0 else { return }
        openStream()
    }

    /// The app went to the background on the phone: its screens are dark, so
    /// capture stops on the Mac even though the viewers still own the stream.
    /// Coming back is `returnedFromBackground()`.
    public func enteredBackground() async {
        guard streamTask != nil else { return }
        await closeStream()
    }

    /// The app came back from the background: whatever the layer holds is
    /// stale, so flush it and restart decoding from a key frame.
    public func returnedFromBackground() async {
        guard owners.count > 0 else { return }
        flush(removeImage: false)
        if streamTask == nil {
            openStream()
        } else {
            await requestKeyFrame()
        }
    }

    // MARK: - Private

    /// The one place that starts a connection: a stream already open is left
    /// alone, so two viewers never open two.
    private func openStream() {
        guard streamTask == nil else { return }
        startedAt = Date()
        timeToFirstKeyFrame = nil
        streamSize = nil
        renderedFramesPerSecond = 0
        frameRateWindowStart = nil
        frameRateWindowStartCount = enqueuedFrameCount
        errorMessage = nil
        isReconnecting = false
        playback.reset()
        formatDescription = nil
        formatConfiguration = nil
        lastAckedSequence = nil
        streamGeneration += 1
        let generation = streamGeneration
        let events = connector(.desktop, maxWidth, maxHeight)
        streamTask = Task {
            do {
                for try await event in events {
                    guard streamGeneration == generation else { return }
                    switch event {
                    case .reconnecting:
                        isReconnecting = true
                        // A new connection restarts the engine's sequences
                        // at 0: reset the ACK state, or the ACKs stall.
                        lastAckedSequence = nil
                        flush(removeImage: false)
                    case .frame(let frame):
                        isReconnecting = false
                        await handle(frame, generation: generation)
                    case .browserIdle, .ended, .control, .inputRefused:
                        continue
                    }
                }
            } catch is CancellationError {
                // Stopped: not an error.
            } catch {
                if streamGeneration == generation {
                    show(error)
                }
            }
            if streamGeneration == generation {
                streamTask = nil
            }
        }
    }

    /// Stops the connection and tells maxd to stop watching, so capture ends
    /// on the engine side.
    private func closeStream() async {
        let generation = streamGeneration
        streamTask?.cancel()
        streamTask = nil
        do {
            try await client.stop()
        } catch {
            if streamGeneration == generation {
                errorMessage = liveStreamErrorText(for: error)
            }
        }
        // A restart that landed while the stop call was in flight owns the
        // state now; wiping it would clear the new stream's first frame.
        guard streamGeneration == generation else { return }
        flush(removeImage: true)
        latestFrameDate = nil
        isReconnecting = false
        renderedFramesPerSecond = 0
        frameRateWindowStart = nil
        startedAt = nil
    }

    /// Handles one frame of `generation`. The awaits inside (a key-frame
    /// request, an ACK) let a stop and a restart interleave on the main
    /// actor, so after each one the generation is checked again: the old
    /// stream's frame must not flush, enqueue into, or ACK against the
    /// stream that replaced it.
    private func handle(_ frame: LiveFrame, generation: Int) async {
        let desktop: DesktopFrame
        do {
            desktop = try DesktopFrame(frame: frame)
        } catch {
            flush(removeImage: false)
            await requestKeyFrame(generation: generation)
            return
        }
        if displayLayer.sampleBufferRenderer.status == .failed
            || displayLayer.sampleBufferRenderer.requiresFlushToResumeDecoding
        {
            flush(removeImage: false)
            await requestKeyFrame(generation: generation)
            guard streamGeneration == generation, desktop.isKeyFrame else { return }
        }
        switch playback.receive(desktop) {
        case .enqueue:
            if enqueue(desktop, generation: generation) {
                await acknowledge(desktop.sequence, generation: generation)
            }
        case .dropAndRequestKeyFrame:
            await requestKeyFrame(generation: generation)
        case .flushDropAndRequestKeyFrame:
            flush(removeImage: false)
            await requestKeyFrame(generation: generation)
        }
    }

    /// Hands the frame to the display layer; true when it was enqueued,
    /// which is the moment its sequence may be ACKed to the host.
    private func enqueue(_ frame: DesktopFrame, generation: Int) -> Bool {
        do {
            if let configuration = frame.configuration,
                configuration != formatConfiguration
            {
                formatDescription = try makeDesktopFormatDescription(
                    configuration: configuration,
                    width: frame.width,
                    height: frame.height
                )
                formatConfiguration = configuration
            }
            guard let formatDescription else { return false }
            let sampleBuffer = try makeDesktopSampleBuffer(
                frame: frame, formatDescription: formatDescription
            )
            displayLayer.sampleBufferRenderer.enqueue(sampleBuffer)
            enqueuedFrameCount += 1
            streamSize = CGSize(width: frame.width, height: frame.height)
            recordEnqueuedFrame(isKeyFrame: frame.isKeyFrame)
            latestFrameDate = frame.captureDate
            errorMessage = nil
            return true
        } catch {
            flush(removeImage: false)
            Task { await requestKeyFrame(generation: generation) }
            return false
        }
    }

    /// Updates `timeToFirstKeyFrame` and the one-second fps window. Both numbers go to the log.
    private func recordEnqueuedFrame(isKeyFrame: Bool) {
        let now = Date()
        if isKeyFrame, timeToFirstKeyFrame == nil, let startedAt {
            let firstKey = now.timeIntervalSince(startedAt)
            timeToFirstKeyFrame = firstKey
            desktopLiveLogger.debug("first key frame after \(firstKey) seconds")
        }
        guard let frameRateWindowStart else {
            self.frameRateWindowStart = now
            frameRateWindowStartCount = enqueuedFrameCount
            return
        }
        let elapsed = now.timeIntervalSince(frameRateWindowStart)
        guard elapsed >= 1 else { return }
        let framesPerSecond = Double(enqueuedFrameCount - frameRateWindowStartCount) / elapsed
        renderedFramesPerSecond = framesPerSecond
        desktopLiveLogger.debug("rendered \(framesPerSecond) frames per second")
        self.frameRateWindowStart = now
        frameRateWindowStartCount = enqueuedFrameCount
    }

    /// Sends the cumulative ACK for an enqueued frame. Every enqueued
    /// frame is ACKed (coalescing is allowed, not required), awaited in
    /// the receive loop so ACKs reach the host in sequence order. A
    /// dropped delta is never ACKed on its own; the fresh key frame that
    /// resumes playback ACKs past it.
    private func acknowledge(_ sequence: UInt64, generation: Int) async {
        guard streamGeneration == generation else { return }
        if let lastAckedSequence, sequence <= lastAckedSequence { return }
        lastAckedSequence = sequence
        do {
            try await client.acknowledgeDesktopFrame(sequence: sequence)
        } catch {
            // The stream itself reports a dead connection; a failed ACK
            // on a closing socket needs no second message. The host's
            // stall recovery resumes with a key frame if it stays open.
        }
    }

    /// Asks for a key frame. A `generation` from a frame handler is
    /// checked first, so a replaced stream never spends the new
    /// stream's one request a second; the background-return path passes
    /// none and always asks.
    private func requestKeyFrame(generation: Int? = nil) async {
        if let generation, streamGeneration != generation { return }
        // At most one request a second: each one resets the engine-side
        // queue, so asking on every dropped delta could clear the very
        // key frame it asked for before it is sent.
        let now = Date()
        if let lastKeyFrameRequest, now.timeIntervalSince(lastKeyFrameRequest) < 1 {
            return
        }
        lastKeyFrameRequest = now
        do {
            try await client.requestKeyFrame()
        } catch {
            // The stream itself reports a dead connection; a failed key
            // request on a closing socket needs no second message.
        }
    }

    private func flush(removeImage: Bool) {
        playback.reset()
        formatDescription = nil
        formatConfiguration = nil
        if removeImage {
            displayLayer.sampleBufferRenderer.flush(removingDisplayedImage: true, completionHandler: nil)
        } else {
            displayLayer.sampleBufferRenderer.flush()
        }
    }

    /// The stream ended with an error: the owner reads what happened in
    /// their words, the log keeps the error itself, and the last frame goes
    /// away, because a locked or ungranted desktop must not look like a
    /// frozen live picture.
    private func show(_ error: Error) {
        flush(removeImage: true)
        latestFrameDate = nil
        desktopLiveLogger.error("desktop stream failed: \(String(describing: error), privacy: .public)")
        errorMessage = liveStreamErrorText(for: error)
    }
}
