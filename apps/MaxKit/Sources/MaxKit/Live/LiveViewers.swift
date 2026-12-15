import SwiftUI

/// The desktop in the full-screen viewer. It is one more viewer of the card's
/// stream, never a second one: appearing adds an owner and leaving takes it
/// away, so closing the viewer leaves the card's picture running.
public struct LiveDesktopViewer: View {
    private static let fallbackFrameSize = CGSize(width: 1600, height: 1000)

    @Bindable private var model: DesktopLiveViewModel
    @State private var zoom = LiveViewerZoom.fit

    public init(model: DesktopLiveViewModel) {
        self.model = model
    }

    public var body: some View {
        let hasPicture = model.errorMessage == nil && model.latestFrameDate != nil
        LiveViewerScreen(
            title: localized("Desktop", table: "Shared"),
            label: localized("Live desktop", table: "Live"),
            frameSize: model.streamSize ?? Self.fallbackFrameSize,
            captureDate: model.latestFrameDate,
            isPictureVisible: hasPicture,
            zoom: $zoom
        ) {
            if let error = model.errorMessage {
                LiveStreamNotice(kind: .failed(error), retry: retry)
            } else if model.latestFrameDate == nil {
                LiveStreamNotice(
                    kind: .waiting(localized("Waiting for the Mac desktop…", table: "Live")), retry: retry
                )
            } else {
                DesktopDisplayLayerView(layer: model.displayLayer, aspectRatio: frameAspectRatio)
            }
        }
        .task { await model.start() }
        .onAppear { LiveViewVisibility.shared.viewAppeared() }
        .onDisappear {
            LiveViewVisibility.shared.viewDisappeared()
            Task { await model.stop() }
        }
    }

    /// The stream's width over its height; 16:10 until a frame says otherwise.
    private var frameAspectRatio: CGFloat {
        guard let size = model.streamSize, size.height > 0 else { return 16 / 10 }
        return size.width / size.height
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: false) {
            Task { await model.retry() }
        }
    }
}

/// The shared browser in the full-screen viewer, on the same stream the card
/// or the browser sheet is showing.
public struct LiveBrowserViewer: View {
    private static let fallbackFrameSize = CGSize(width: 1024, height: 640)

    @Bindable private var model: LiveViewModel
    @State private var zoom = LiveViewerZoom.fit
    #if os(iOS)
    @State private var usesTrackpad = true
    #endif

    public init(model: LiveViewModel) {
        self.model = model
    }

    public var body: some View {
        let frame = model.latestFrame
        let hasPicture =
            model.errorMessage == nil && model.browserState.display == .live
            && model.latestFrameImage != nil
        LiveViewerScreen(
            title: localized("Browser", table: "Shared"),
            label: localized("Live browser", table: "Live"),
            frameSize: frame.map { CGSize(width: $0.width, height: $0.height) }
                ?? Self.fallbackFrameSize,
            captureDate: frame?.captureDate,
            isPictureVisible: hasPicture,
            capturesPageInput: model.canSendInput,
            zoom: $zoom
        ) {
            if let error = model.errorMessage {
                LiveStreamNotice(kind: .failed(error), retry: retry)
            } else if let image = model.latestFrameImage, model.browserState.display == .live {
                Image(image, scale: 1, label: Text("Browser", tableName: "Shared", bundle: .module))
                    .resizable()
                    .scaledToFit()
                    .overlay {
                        if model.canSendInput, let runID = model.controlRunID {
                            // Transform the picture and its input together. Native
                            // local coordinates already account for pan and zoom.
                            inputCapture(runID: runID)
                                .id(runID)
                        }
                    }
            } else if model.browserState.display == .idle {
                MaxTheme.text(
                    localized("Max is not using the browser right now", table: "Live"), style: .body,
                    color: .cardText
                )
                .multilineTextAlignment(.center)
                .padding(MaxTheme.Spacing.screenMargin)
            } else {
                LiveStreamNotice(
                    kind: .waiting(localized("Waiting for the browser…", table: "Live")), retry: retry
                )
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if model.canTakeControl || model.canSendInput || model.controlErrorMessage != nil {
                VStack(spacing: 8) {
                    #if os(iOS)
                    if model.canSendInput {
                        Toggle(isOn: $usesTrackpad) {
                            MaxTheme.text(localized("Trackpad", table: "Live"), style: .caption, color: .cardText)
                        }
                        .accessibilityIdentifier("live-trackpad-mode")
                    }
                    #endif
                    LiveControlControls(model: model)
                }
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.vertical, 8)
                .background(Color.black)
            }
        }
        .task { await model.start() }
        .onAppear { LiveViewVisibility.shared.viewAppeared() }
        .onDisappear {
            LiveViewVisibility.shared.viewDisappeared()
            Task { await model.stop() }
        }
    }

    @ViewBuilder
    private func inputCapture(runID: String) -> some View {
        #if os(iOS)
        if usesTrackpad {
            LiveTrackpadView { send($0, from: runID) }
        } else {
            LiveInputCaptureView { send($0, from: runID) }
        }
        #else
        LiveInputCaptureView { send($0, from: runID) }
        #endif
    }

    private func send(_ events: [LiveInputEvent], from runID: String) {
        guard liveCaptureMatchesRun(
            capturedRunID: runID, currentRunID: model.controlRunID
        ) else { return }
        model.sendInput(events)
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: false) {
            Task { await model.retry() }
        }
    }
}
