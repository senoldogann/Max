import Foundation
import SwiftUI

/// The age of a frame as a short caption, for example "3s ago", in the given locale.
public func liveFrameAgeText(captureDate: Date, now: Date, locale: Locale) -> String {
    let seconds = max(0, Int(now.timeIntervalSince(captureDate)))
    if seconds == 0 {
        return String(localized: LocalizedStringResource("just now", table: "Shared", locale: locale, bundle: .module))
    }
    return String(localized: LocalizedStringResource("\(seconds)s ago", table: "Live", locale: locale, bundle: .module))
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
                            .maxPointerCursor(when: !model.canSendInput)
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
