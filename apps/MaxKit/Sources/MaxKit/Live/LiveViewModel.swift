import Foundation
import ImageIO
import SwiftUI

/// Decodes a JPEG payload into a `CGImage` off the main actor. Returns nil
/// when the payload is not a decodable image.
///
/// The pixels are decoded here, not at draw time: without
/// `kCGImageSourceShouldCacheImmediately` ImageIO hands back a lazy image
/// that the main thread decodes the first time it draws the frame.
private func decodeJPEG(_ data: Data) -> CGImage? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else {
        return nil
    }
    let options = [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
    return CGImageSourceCreateImageAtIndex(source, 0, options)
}

/// The live browser view: subscribes to maxd's live stream and shows the
/// newest JPEG frame, scaled to fit.
///
/// While one frame decodes, only the newest arrival waits to decode
/// next, so a slow decode never queues up behind the stream and the
/// picture still ends on the newest frame. Capture runs only while a
/// view that owns this model is on screen: the card and the sheet share
/// one model, so appearing starts the stream for the first owner and disappearing
/// stops it only when the last owner leaves.
@MainActor
@Observable
public final class LiveViewModel: Identifiable {
    public private(set) var latestFrameImage: CGImage?
    public private(set) var latestFrame: LiveFrame?
    public private(set) var errorMessage: String?
    /// The stream state folded from live events; the view renders its display.
    public private(set) var browserState = LiveBrowserStreamState()

    /// The run the controls act on, named by the chat that shows this
    /// view; nil where no run is in context (the profile preview).
    public var controlRunID: String? {
        didSet {
            if oldValue != controlRunID {
                discardControlWork()
            }
        }
    }
    /// Whether the engine lists `live_remote_input`; without it no
    /// control buttons show and no input is ever sent.
    public var remoteInputAvailable = false
    /// The run waits on the owner (task 249): offer Continue.
    public var helpPending = false
    /// Why the last take-control, hand-back or input batch failed, in
    /// the owner's words; the picture stays live beside it.
    public internal(set) var controlErrorMessage: String?
    var inputBatcher = LiveInputBatcher()
    var inputFlushTask: Task<Void, Never>?
    /// Control sends in the order they were asked for: a hand-back must
    /// never overtake the input typed just before it.
    var controlSendTask: Task<Void, Never>?
    var controlEpoch: UInt64 = 0

    let client: LiveClient
    private let baseURL: URL
    private let token: String
    private let maxWidth: Int
    private let maxHeight: Int
    private var streamTask: Task<Void, Never>?
    /// Which stream the task, and any stop in flight, belong to. A stop
    /// cancels without waiting, so an old stream can still be winding
    /// down when the next one starts; the generation keeps the old
    /// stream's exit and the overtaken stop from touching the new one.
    private var streamGeneration = 0
    /// The one running JPEG decode and the newest frame waiting on it.
    private var decodeGate = LiveFrameDecodeGate()
    /// The views sharing this stream, so the card and the sheet never stop
    /// each other's stream while one of them is still on screen.
    private var owners = LiveStreamOwners()

    public init(
        client: LiveClient,
        baseURL: URL,
        token: String,
        maxWidth: Int,
        maxHeight: Int
    ) {
        self.client = client
        self.baseURL = baseURL
        self.token = token
        self.maxWidth = maxWidth
        self.maxHeight = maxHeight
    }

    /// Starts the live stream for one more owner. A stream that is already
    /// running stays running; one that ended on its own starts again for
    /// the new owner.
    public func start() async {
        _ = owners.acquire()
        openStream()
    }

    /// Opens the stream again after it failed, for the views that already
    /// own it; a stream that is running, or has no owner left, is left
    /// alone. The one running-stream failure the owner can retry is a
    /// frame that did not decode: its notice's Try again restarts the
    /// stream instead of doing nothing behind a live socket.
    public func retry() async {
        guard owners.count > 0 else { return }
        if streamTask != nil, errorMessage == frameDecodeError {
            streamTask?.cancel()
            streamTask = nil
        }
        openStream()
    }

    private func openStream() {
        guard streamTask == nil else { return }
        errorMessage = nil
        // A fresh stream starts from no frame: a retry never shows the
        // frozen frame of the stream that just ended, and never waits on
        // a decode of the old stream's frame. The previous stream's
        // ended or reconnecting state must not carry over either.
        browserState = LiveBrowserStreamState()
        controlErrorMessage = nil
        discardControlWork()
        latestFrameImage = nil
        latestFrame = nil
        decodeGate.reset()
        // One generation per stream: a stop cancels the task but does not
        // wait for it, so the old task can still be winding down when the
        // next stream starts. Its exit must not clear the new stream's
        // task, and its error or ended state must not show over the new
        // stream's picture.
        streamGeneration += 1
        let generation = streamGeneration
        streamTask = Task {
            do {
                for try await event in client.connect(
                    baseURL: baseURL,
                    token: token,
                    stream: .browser,
                    maxWidth: maxWidth,
                    maxHeight: maxHeight
                ) {
                    guard streamGeneration == generation else { return }
                    handle(event, generation: generation)
                }
                // The stream closed cleanly: the frame on screen is stale.
                applyEnd(generation: generation, errorMessage: nil)
            } catch is CancellationError {
                // Stopped: not an error.
            } catch {
                applyEnd(generation: generation, errorMessage: liveStreamErrorText(for: error))
            }
            if streamGeneration == generation {
                streamTask = nil
            }
        }
    }

    private func applyEnd(generation: Int, errorMessage: String?) {
        guard
            let outcome = liveStreamEnd(
                state: browserState, generation: generation, current: streamGeneration,
                errorMessage: errorMessage
            )
        else { return }
        browserState = outcome.state
        discardControlWork()
        if let message = outcome.errorMessage {
            self.errorMessage = message
        }
    }

    /// Stops the stream for one owner, and tells maxd to stop watching only
    /// when the last owner leaves. A release with no owners stops nothing.
    public func stop() async {
        guard owners.release() else { return }
        let generation = streamGeneration
        streamTask?.cancel()
        streamTask = nil
        browserState.applyStreamEnded()
        discardControlWork()
        do {
            try await client.stop()
        } catch {
            if streamGeneration == generation {
                errorMessage = liveStreamErrorText(for: error)
            }
        }
    }

    private func handle(_ event: LiveStreamEvent, generation: Int) {
        let wasHolding = canSendInput
        browserState.apply(event)
        switch event {
        case .reconnecting, .ended:
            discardControlWork()
        case .control where wasHolding && !canSendInput:
            discardControlWork()
        default:
            break
        }
        switch event {
        case .inputRefused:
            controlErrorMessage = String(
                localized: "The page cannot take input right now.", table: "Live", bundle: .module
            )
        case .control(.owner, _):
            controlErrorMessage = nil
        case .browserIdle(true):
            // The page went blank: the last picture is stale and must
            // not come back when idle ends, in the mini player or the
            // full view, before the new page's first frame (task 780).
            latestFrameImage = nil
            latestFrame = nil
            decodeGate.reset()
            // Idle has its own screen; a decode error left over from
            // the last picture must not cover it, where no new frame
            // is coming to clear it.
            if errorMessage == frameDecodeError {
                errorMessage = nil
            }
        case .reconnecting(_):
            if errorMessage == frameDecodeError {
                errorMessage = nil
            }
        default:
            break
        }
        guard case .frame(let frame) = event, frame.frameType == .jpeg else { return }
        if let toDecode = decodeGate.offer(frame) {
            decode(toDecode, generation: generation)
        }
    }

    /// The one error a frame that does not decode raises. Named once so
    /// a later frame that decodes clears exactly this error and never a
    /// stream error that landed meanwhile.
    private var frameDecodeError: String {
        String(localized: "The live view frame could not be shown.", table: "Live", bundle: .module)
    }

    private func decode(_ frame: LiveFrame, generation: Int) {
        let payload = frame.payload
        Task {
            let image = await Task.detached { decodeJPEG(payload) }.value
            // A decode that outlives its stream must not bring the old
            // frame back over a retry, nor release the new stream's
            // decode; one that lands after the stream ended must not
            // cover the end, or its error, with a picture either. The
            // ended case still releases the gate: a frame arriving
            // after the end un-ends the state, and it must decode
            // instead of waiting on a decode that already finished.
            guard self.streamGeneration == generation else { return }
            guard !self.browserState.isEnded else {
                self.decodeGate.reset()
                return
            }
            // A frame the gate no longer holds was invalidated while
            // it decoded (the page went blank): its picture is stale
            // and must not come back over the idle state.
            guard self.decodeGate.decoding == frame else { return }
            let next = self.decodeGate.finish(frame)
            if let image {
                self.latestFrameImage = image
                self.latestFrame = frame
                if self.errorMessage == self.frameDecodeError {
                    self.errorMessage = nil
                }
            } else if next == nil {
                // The newest frame is not a picture: say so instead of
                // leaving the previous frame up as if it were current,
                // or a live state with no picture and no reason. A
                // newer frame already waiting gets its chance first.
                // Idle and reconnecting keep their own screens, and an
                // error already showing (a failed stop, say) is not
                // this decode's to replace.
                self.latestFrameImage = nil
                self.latestFrame = nil
                let display = self.browserState.display
                if display == .live || display == .waiting,
                    self.errorMessage == nil || self.errorMessage == self.frameDecodeError
                {
                    self.errorMessage = self.frameDecodeError
                }
            }
            if let next {
                self.decode(next, generation: generation)
            }
        }
    }
}
