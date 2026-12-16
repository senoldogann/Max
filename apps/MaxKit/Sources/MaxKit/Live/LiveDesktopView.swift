import Foundation
import SwiftUI

/// Shows the desktop stream, or why there is none. A tap on the picture, or
/// the expand control on it, opens the full-screen viewer on the same stream.
public struct LiveDesktopView: View {
    @Bindable private var model: DesktopLiveViewModel
    /// False where the surrounding panel draws its own status line under
    /// the picture (the Mac inspector), so the caption never shows twice.
    private let showsCaption: Bool
    /// Where the caller owns the one expand path (the Mac inspector's
    /// viewer window): a double click on the picture and the expand
    /// control call it, and this view never opens a viewer of its own.
    private let onExpand: (() -> Void)?
    @Environment(\.scenePhase) private var scenePhase
    @State private var isViewerOpen = false
    /// Serializes scene-phase stops/starts so a stop's socket close
    /// cannot land on a restarted stream.
    @State private var scenePhaseTask: Task<Void, Never>?

    public init(
        model: DesktopLiveViewModel, showsCaption: Bool = true, onExpand: (() -> Void)? = nil
    ) {
        self.model = model
        self.showsCaption = showsCaption
        self.onExpand = onExpand
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ZStack(alignment: .topTrailing) {
                picture
                if let error = model.errorMessage {
                    LiveStreamNotice(kind: .failed(error), retry: retry)
                } else if model.latestFrameDate == nil {
                    LiveStreamNotice(kind: .waiting(localized("Waiting for the Mac desktop…", table: "Live")), retry: retry)
                } else if !isViewerOpen {
                    LiveExpandButton { expand() }
                        .padding(8)
                }
            }
            .aspectRatio(streamAspectRatio, contentMode: .fit)
            .frame(maxWidth: .infinity)
            if showsCaption, let date = model.latestFrameDate {
                caption(date: date)
            }
        }
        .task { await model.start() }
        .onAppear { LiveViewVisibility.shared.viewAppeared() }
        .onDisappear {
            LiveViewVisibility.shared.viewDisappeared()
            scenePhaseTask?.cancel()
            Task { await model.stop() }
        }
        .onChange(of: scenePhase) { _, phase in
            #if os(iOS)
                // Backgrounding stops the stream and closes the socket,
                // so capture ends on the Mac even while the full-screen
                // viewer still owns it. Coming back restarts a fresh stream
                // from a key frame.
                let previous = scenePhaseTask
                scenePhaseTask = Task {
                    await previous?.value
                    guard !Task.isCancelled else { return }
                    switch phase {
                    case .background: await model.enteredBackground()
                    case .active: await model.returnedFromBackground()
                    default: break
                    }
                }
            #else
                if phase == .active {
                    Task { await model.returnedFromBackground() }
                }
            #endif
        }
        #if os(iOS)
            .fullScreenCover(isPresented: $isViewerOpen) {
                LiveDesktopViewer(model: model)
            }
        #else
            .sheet(isPresented: $isViewerOpen) {
                LiveDesktopViewer(model: model)
                    .frame(minWidth: 900, minHeight: 560)
            }
        #endif
    }

    /// The display layer, or a black field while the full-screen viewer hosts
    /// the layer: one view at a time owns it, so two hosts never fight over it.
    @ViewBuilder
    private var picture: some View {
        Group {
            if isViewerOpen {
                Color.black
            } else {
                DesktopDisplayLayerView(layer: model.displayLayer, aspectRatio: streamAspectRatio)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard))
        .contentShape(Rectangle())
        // Only the picture opens the viewer: the notice's Try again,
        // while the stream is down, keeps its own tap.
        .onTapGesture(count: liveExpandTapCount(callerExpands: onExpand != nil)) {
            guard model.errorMessage == nil, model.latestFrameDate != nil else { return }
            expand()
        }
        .maxPointerCursor(when: model.errorMessage == nil && model.latestFrameDate != nil)
    }

    /// The caller's expand path when it has one, else this view's own viewer.
    private func expand() {
        if let onExpand { onExpand() } else { isViewerOpen = true }
    }

    /// Starts the stream again after it failed; a stream still running is left alone.
    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: false) {
            Task { await model.retry() }
        }
    }

    /// The stream's aspect ratio, or 16:10 until the first frame says what the Mac's display is.
    private var streamAspectRatio: CGFloat {
        if let size = model.streamSize, size.height > 0 {
            return size.width / size.height
        }
        return 16 / 10
    }

    private func caption(date: Date) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            HStack(spacing: 6) {
                Circle()
                    .fill(
                        model.isReconnecting
                            ? MaxTheme.ColorToken.textSecondary.color
                            : MaxTheme.ColorToken.statusGreen.color
                    )
                    .frame(width: 8, height: 8)
                if model.isReconnecting {
                    MaxTheme.text(localized("Reconnecting…", table: "Live"), style: .caption)
                } else {
                    MaxTheme.text(localized("Live", table: "Live"), style: .caption)
                    MaxTheme.verbatim(
                        liveFrameAgeText(
                            captureDate: date, now: context.date, locale: .current),
                        style: .caption
                    )
                }
            }
        }
    }
}
