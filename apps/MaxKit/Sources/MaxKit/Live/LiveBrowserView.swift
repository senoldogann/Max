import Foundation
import ImageIO
import SwiftUI

/// The age of a frame as a short caption, for example "3s ago", in the given locale.
public func liveFrameAgeText(captureDate: Date, now: Date, locale: Locale) -> String {
    let seconds = max(0, Int(now.timeIntervalSince(captureDate)))
    if seconds == 0 {
        return String(localized: LocalizedStringResource("just now", table: "Shared", locale: locale, bundle: .module))
    }
    return String(localized: LocalizedStringResource("\(seconds)s ago", table: "Live", locale: locale, bundle: .module))
}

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
    public var controlRunID: String?
    /// Whether the engine lists `live_remote_input`; without it no
    /// control buttons show and no input is ever sent.
    public var remoteInputAvailable = false
    /// Why the last take-control, hand-back or input batch failed, in
    /// the owner's words; the picture stays live beside it.
    public internal(set) var controlErrorMessage: String?
    var inputBatcher = LiveInputBatcher()
    var inputFlushTask: Task<Void, Never>?
    /// Control sends in the order they were asked for: a hand-back must
    /// never overtake the input typed just before it.
    var controlSendTask: Task<Void, Never>?

    /// Whether the take-control buttons show for the named run.
    public var canTakeControl: Bool {
        liveCanTakeControl(
            available: remoteInputAvailable, holder: browserState.holder,
            holderRunID: browserState.holderRunID, runID: controlRunID
        )
    }

    /// Whether input may travel now: only while the owner holds the run.
    public var canSendInput: Bool {
        liveInputAllowed(
            available: remoteInputAvailable, holder: browserState.holder,
            holderRunID: browserState.holderRunID, runID: controlRunID
        )
    }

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
        inputBatcher = LiveInputBatcher()
        inputFlushTask?.cancel()
        inputFlushTask = nil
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
        do {
            try await client.stop()
        } catch {
            if streamGeneration == generation {
                errorMessage = liveStreamErrorText(for: error)
            }
        }
    }

    private func handle(_ event: LiveStreamEvent, generation: Int) {
        browserState.apply(event)
        switch event {
        case .inputRefused:
            controlErrorMessage = String(
                localized: "The page cannot take input right now.", table: "Live", bundle: .module
            )
        case .control(.owner, _):
            controlErrorMessage = nil
        case .browserIdle(true), .reconnecting(_):
            // Idle and reconnecting have their own screens; a decode
            // error left over from the last picture must not cover
            // them, least of all idle, where no new frame is coming
            // to clear it.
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
            // cover the end, or its error, with a picture either.
            guard self.streamGeneration == generation, !self.browserState.isEnded else {
                return
            }
            let next = self.decodeGate.finish()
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

/// Shows the newest live browser frame, or why there is none. A tap on the
/// frame, or the expand control on it, opens the full-screen viewer on the
/// same stream.
public struct LiveBrowserView: View {
    @Bindable private var model: LiveViewModel
    /// False where a chat's run already owns the stream (the Mac's
    /// chat card, the inspector lending the chat's frame): this view
    /// then draws the frame without starting or stopping it.
    private let managesStream: Bool
    /// False where the surrounding panel draws its own status line and
    /// control buttons under the picture (the Mac inspector), so neither
    /// shows twice.
    private let showsCaptionAndControls: Bool
    /// Where the caller owns the one expand path (the Mac inspector's
    /// viewer window): a double click on the picture and the expand
    /// control call it, and this view never opens a viewer of its own.
    private let onExpand: (() -> Void)?
    @State private var isViewerOpen = false

    public init(
        model: LiveViewModel, managesStream: Bool = true, showsCaptionAndControls: Bool = true,
        onExpand: (() -> Void)? = nil
    ) {
        self.model = model
        self.managesStream = managesStream
        self.showsCaptionAndControls = showsCaptionAndControls
        self.onExpand = onExpand
    }

    public var body: some View {
        Group {
            if case .ended(let error) = model.browserState.display {
                // The stream finished: the error (or the end) is what the
                // owner reads, never a stale "Reconnecting…". maxd closes
                // the stream cleanly only when it shuts down, so a clean
                // end is said with a way back once it is up again.
                LiveStreamNotice(
                    kind: .failed(error ?? String(localized: "The live view ended.", table: "Live", bundle: .module)),
                    retry: retry
                )
            } else if model.browserState.display == .reconnecting {
                // The socket dropped and the client is retrying: the
                // stale frame stays hidden, so a frozen picture never
                // reads as live while the reconnect runs.
                LiveStreamNotice(kind: .waiting(localized("Reconnecting…", table: "Live")), retry: retry)
            } else if let error = model.errorMessage {
                LiveStreamNotice(kind: .failed(error), retry: retry)
            } else if let image = model.latestFrameImage, let frame = model.latestFrame,
                model.browserState.display == .live
            {
                VStack(alignment: .leading, spacing: 8) {
                    ZStack(alignment: .topTrailing) {
                        Image(image, scale: 1, label: Text("Browser", tableName: "Shared", bundle: .module))
                            .resizable()
                            .scaledToFit()
                            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard))
                            .overlay {
                                if model.canSendInput {
                                    captureOverlay(image: image)
                                }
                            }
                            .contentShape(Rectangle())
                            // While the owner holds the run, a tap goes to the
                            // page through the capture overlay, not the viewer.
                            .onTapGesture(count: liveExpandTapCount(callerExpands: onExpand != nil)) {
                                if !model.canSendInput { expand() }
                            }
                        if !isViewerOpen {
                            LiveExpandButton { expand() }
                                .padding(8)
                        }
                    }
                    if showsCaptionAndControls {
                        caption(frame: frame)
                        LiveControlControls(model: model)
                    }
                }
            } else if model.browserState.display == .idle {
                idleState
            } else {
                LiveStreamNotice(kind: .waiting(localized("Waiting for the browser…", table: "Live")), retry: retry)
            }
        }
        .task {
            if managesStream { await model.start() }
        }
        .onAppear { LiveViewVisibility.shared.viewAppeared() }
        .onDisappear {
            LiveViewVisibility.shared.viewDisappeared()
            if managesStream { Task { await model.stop() } }
        }
        #if os(iOS)
            .fullScreenCover(isPresented: $isViewerOpen) {
                LiveBrowserViewer(model: model)
            }
        #else
            .sheet(isPresented: $isViewerOpen) {
                LiveBrowserViewer(model: model)
                    .frame(minWidth: 900, minHeight: 560)
            }
        #endif
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: false) {
            Task { await model.retry() }
        }
    }

    /// The caller's expand path when it has one, else this view's own viewer.
    private func expand() {
        if let onExpand { onExpand() } else { isViewerOpen = true }
    }

    /// The idle state: an icon and one line, and no Live caption. The
    /// frame is empty on purpose: a blank page is not a live picture. The
    /// globe is neutral, so the screen's one accent stays its own.
    private var idleState: some View {
        VStack(spacing: 12) {
            MaxIcon.globe.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(
                    width: MaxStateMetrics.iconCircle,
                    height: MaxStateMetrics.iconCircle
                )
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(
                localized("Max is not using the browser right now", table: "Live"), style: .body
            )
            .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .combine)
    }

    /// Capture over the picture itself, not its letterbox, so a tap's
    /// fraction is the place on the page the owner touched.
    private func captureOverlay(image: CGImage) -> some View {
        GeometryReader { geometry in
            if let rect = livePictureRect(
                imageSize: CGSize(width: image.width, height: image.height),
                in: CGRect(origin: .zero, size: geometry.size)
            ) {
                LiveInputCaptureView { events in
                    model.sendInput(events)
                }
                .frame(width: rect.width, height: rect.height)
                .offset(x: rect.minX, y: rect.minY)
            }
        }
    }

    private func caption(frame: LiveFrame) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            HStack(spacing: 6) {
                Circle()
                    .fill(MaxTheme.ColorToken.statusGreen.color)
                    .frame(width: 8, height: 8)
                MaxTheme.text(localized("Live", table: "Live"), style: .caption)
                MaxTheme.verbatim(liveFrameAgeText(captureDate: frame.captureDate, now: context.date, locale: .current), style: .caption)
            }
        }
    }
}
