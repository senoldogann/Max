import AVFoundation
import CoreMedia
import Foundation
import SwiftUI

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
    /// Frames handed to the display layer since this model started; the
    /// rendered frame rate is measured from this against wall time.
    public private(set) var enqueuedFrameCount = 0
    /// Rendered fps over the last completed one-second window of
    /// enqueued frames; zero until then and after the stream stops.
    public private(set) var renderedFramesPerSecond: Double = 0
    /// Seconds from `start()` to the first enqueued key frame, if any.
    public private(set) var timeToFirstKeyFrame: TimeInterval?

    /// The layer the view hosts. Owned here so frames enqueue even while
    /// SwiftUI rebuilds the representable around it.
    public let displayLayer = AVSampleBufferDisplayLayer()

    private let client: LiveClient
    private let baseURL: URL
    private let token: String
    private let maxWidth: Int
    private let maxHeight: Int
    private var streamTask: Task<Void, Never>?
    private var playback = DesktopPlaybackState()
    private var formatDescription: CMVideoFormatDescription?
    private var formatConfiguration: Data?
    /// The view wants the stream; a return from the background restarts a
    /// stream the system killed while the app was away.
    private var wantsStream = false
    private var lastKeyFrameRequest: Date?
    /// The newest sequence ACKed on this connection. ACKs are cumulative
    /// and must never go backwards, so anything at or below this is not
    /// sent again; a fresh connection resets it.
    private var lastAckedSequence: UInt64?
    private var startedAt: Date?
    /// The open one-second frame-rate window and its starting count.
    private var frameRateWindowStart: Date?
    private var frameRateWindowStartCount = 0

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
        displayLayer.videoGravity = .resizeAspect
        displayLayer.backgroundColor = CGColor(gray: 0, alpha: 1)
    }

    /// Starts the desktop stream. A no-op when already running.
    public func start() async {
        wantsStream = true
        guard streamTask == nil else { return }
        startedAt = Date()
        timeToFirstKeyFrame = nil
        renderedFramesPerSecond = 0
        frameRateWindowStart = nil
        frameRateWindowStartCount = enqueuedFrameCount
        errorMessage = nil
        playback.reset()
        formatDescription = nil
        formatConfiguration = nil
        lastAckedSequence = nil
        streamTask = Task {
            do {
                for try await frame in client.connect(
                    baseURL: baseURL,
                    token: token,
                    stream: .desktop,
                    maxWidth: maxWidth,
                    maxHeight: maxHeight
                ) {
                    await handle(frame)
                }
            } catch is CancellationError {
                // Stopped: not an error.
            } catch {
                show(error)
            }
            streamTask = nil
        }
    }

    /// Stops the stream and tells maxd to stop watching, so capture ends
    /// on the engine side.
    public func stop() async {
        wantsStream = false
        streamTask?.cancel()
        streamTask = nil
        do {
            try await client.stop()
        } catch {
            errorMessage = error.localizedDescription
        }
        flush(removeImage: true)
        latestFrameDate = nil
        renderedFramesPerSecond = 0
        frameRateWindowStart = nil
        startedAt = nil
    }

    /// The app came back from the background: whatever the layer holds is
    /// stale, so flush it and restart decoding from a key frame.
    public func returnedFromBackground() async {
        guard wantsStream else { return }
        flush(removeImage: false)
        if streamTask == nil {
            await start()
        } else {
            await requestKeyFrame()
        }
    }

    // MARK: - Private

    private func handle(_ frame: LiveFrame) async {
        let desktop: DesktopFrame
        do {
            desktop = try DesktopFrame(frame: frame)
        } catch {
            flush(removeImage: false)
            await requestKeyFrame()
            return
        }
        if displayLayer.sampleBufferRenderer.status == .failed
            || displayLayer.sampleBufferRenderer.requiresFlushToResumeDecoding {
            flush(removeImage: false)
            await requestKeyFrame()
            if !desktop.isKeyFrame { return }
        }
        switch playback.receive(desktop) {
        case .enqueue:
            if enqueue(desktop) {
                await acknowledge(desktop.sequence)
            }
        case .dropAndRequestKeyFrame:
            await requestKeyFrame()
        case .flushDropAndRequestKeyFrame:
            flush(removeImage: false)
            await requestKeyFrame()
        }
    }

    /// Hands the frame to the display layer; true when it was enqueued,
    /// which is the moment its sequence may be ACKed to the host.
    private func enqueue(_ frame: DesktopFrame) -> Bool {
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
            recordEnqueuedFrame(isKeyFrame: frame.isKeyFrame)
            latestFrameDate = frame.captureDate
            errorMessage = nil
            return true
        } catch {
            flush(removeImage: false)
            Task { await requestKeyFrame() }
            return false
        }
    }

    /// Updates `timeToFirstKeyFrame` and the one-second fps window.
    private func recordEnqueuedFrame(isKeyFrame: Bool) {
        let now = Date()
        if isKeyFrame, timeToFirstKeyFrame == nil, let startedAt {
            timeToFirstKeyFrame = now.timeIntervalSince(startedAt)
        }
        guard let frameRateWindowStart else {
            self.frameRateWindowStart = now
            frameRateWindowStartCount = enqueuedFrameCount
            return
        }
        let elapsed = now.timeIntervalSince(frameRateWindowStart)
        guard elapsed >= 1 else { return }
        renderedFramesPerSecond =
            Double(enqueuedFrameCount - frameRateWindowStartCount) / elapsed
        self.frameRateWindowStart = now
        frameRateWindowStartCount = enqueuedFrameCount
    }

    /// Sends the cumulative ACK for an enqueued frame. Every enqueued
    /// frame is ACKed (coalescing is allowed, not required), awaited in
    /// the receive loop so ACKs reach the host in sequence order. A
    /// dropped delta is never ACKed on its own; the fresh key frame that
    /// resumes playback ACKs past it.
    private func acknowledge(_ sequence: UInt64) async {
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

    private func requestKeyFrame() async {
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

    /// A coded engine error gets a message the owner can act on, and the
    /// last frame goes away: a locked or ungranted desktop must not look
    /// like a frozen live picture.
    private func show(_ error: Error) {
        flush(removeImage: true)
        latestFrameDate = nil
        if let clientError = error as? LiveClientError,
            case .codedError(let code, _) = clientError
        {
            errorMessage = Self.message(forCode: code)
        } else {
            errorMessage = error.localizedDescription
        }
    }

    private static func message(forCode code: String) -> String {
        switch code {
        case "screen_recording_required":
            return String(
                localized: "Max needs Screen Recording permission on the Mac. Open System Settings, then Privacy & Security, then Screen & System Audio Recording, allow Max, and try again.",
                bundle: .module
            )
        case "desktop_locked":
            return String(
                localized: "The Mac screen is locked. Unlock the Mac to see its desktop.",
                bundle: .module
            )
        case "display_asleep":
            return String(
                localized: "The Mac display is asleep. Wake the Mac to see its desktop.",
                bundle: .module
            )
        default:
            return String(
                localized: "The Mac desktop is unavailable right now.",
                bundle: .module
            )
        }
    }
}

/// Shows the desktop stream, or why there is none.
public struct LiveDesktopView: View {
    @Bindable private var model: DesktopLiveViewModel
    @Environment(\.scenePhase) private var scenePhase
    /// Serializes scene-phase stops/starts so a stop's socket close
    /// cannot land on a restarted stream.
    @State private var scenePhaseTask: Task<Void, Never>?

    public init(model: DesktopLiveViewModel) {
        self.model = model
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ZStack {
                DesktopDisplayLayerView(layer: model.displayLayer)
                    .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard))
                if let error = model.errorMessage {
                    MaxTheme.verbatim(error, style: .caption, color: .destructive)
                        .multilineTextAlignment(.center)
                        .padding(MaxTheme.Spacing.screenMargin)
                } else if model.latestFrameDate == nil {
                    MaxTheme.text(localized("Waiting for the Mac desktop…"), style: .caption)
                        .padding(MaxTheme.Spacing.screenMargin)
                }
                #if DEBUG
                    debugReadout
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                        .padding(8)
                #endif
            }
            .aspectRatio(16 / 10, contentMode: .fit)
            .frame(maxWidth: .infinity)
            if let date = model.latestFrameDate {
                caption(date: date)
            }
        }
        .task { await model.start() }
        .onDisappear {
            scenePhaseTask?.cancel()
            Task { await model.stop() }
        }
        .onChange(of: scenePhase) { _, phase in
            #if os(iOS)
                // Backgrounding stops the stream and closes the socket,
                // so capture ends on the Mac. This view only exists while
                // the Desktop tab is selected, so becoming active with it
                // still here restarts a fresh stream from a key frame.
                let previous = scenePhaseTask
                scenePhaseTask = Task {
                    await previous?.value
                    guard !Task.isCancelled else { return }
                    switch phase {
                    case .background: await model.stop()
                    case .active: await model.start()
                    default: break
                    }
                }
            #else
                if phase == .active {
                    Task { await model.returnedFromBackground() }
                }
            #endif
        }
    }

    private func caption(date: Date) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            HStack(spacing: 6) {
                Circle()
                    .fill(MaxTheme.ColorToken.statusGreen.color)
                    .frame(width: 8, height: 8)
                MaxTheme.text(localized("Live"), style: .caption)
                MaxTheme.verbatim(
                    liveFrameAgeText(captureDate: date, now: context.date, locale: .current),
                    style: .caption
                )
            }
        }
    }

    #if DEBUG
        /// DEBUG-only bench readout; verbatim numbers, no catalog strings.
        private var debugReadout: some View {
            let firstKey =
                model.timeToFirstKeyFrame.map { String(format: "%.2f s", $0) } ?? "—"
            let text = String(
                format: "%.0f fps · first key %@", model.renderedFramesPerSecond, firstKey)
            return MaxTheme.verbatim(text, style: .caption)
                .padding(.horizontal, 8).padding(.vertical, 4)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
        }
    #endif
}
