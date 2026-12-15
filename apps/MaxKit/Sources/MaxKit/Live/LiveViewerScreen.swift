import SwiftUI

/// The control on a live picture that opens the full-screen viewer: a
/// translucent circle, so the glyph reads on a bright page and on a dark one,
/// at the touch target size.
struct LiveExpandButton: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            MaxIcon.maximize.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                .frame(
                    width: MaxTheme.Spacing.chromeButtonSize,
                    height: MaxTheme.Spacing.chromeButtonSize
                )
                .background(Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(Text(localized("Full screen", table: "Live")))
        #if os(macOS)
            .help(Text(localized("Full screen", table: "Live")))
        #endif
    }
}

/// A pinch and a drag that are still under the fingers: the magnification the
/// pinch asks for, where it started, and how far the fingers have moved. One
/// value for both, because the two end together and commit together.
private struct LiveViewerTouch: Equatable {
    var magnification: CGFloat = 1
    var anchor: UnitPoint = .center
    var pan: CGSize = .zero
}

/// The zoomable surface of the full-screen viewer: the frame at its fit size,
/// with the owner's pinch and drag folded in by `LiveViewerZoom` only, so what
/// the gesture shows and what it commits are the same value.
struct LiveViewerCanvas<Content: View>: View {
    let viewSize: CGSize
    let frameSize: CGSize
    let label: LocalizedStringResource
    var capturesPageInput = false
    @Binding var zoom: LiveViewerZoom
    @ViewBuilder let content: () -> Content

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @GestureState private var touch = LiveViewerTouch()

    var body: some View {
        #if os(iOS)
        let page = content().environment(
            \.liveVisiblePage, shownZoom.visiblePage(viewSize: viewSize, frameSize: frameSize)
        )
        #else
        let page = content()
        #endif
        page
            .frame(width: frameSize.width * fitScale, height: frameSize.height * fitScale)
            .scaleEffect(shownZoom.magnification)
            .offset(shownZoom.offset)
            .frame(width: viewSize.width, height: viewSize.height)
            .clipped()
            .contentShape(Rectangle())
            .gesture(zoomTap, including: capturesPageInput ? .subviews : .all)
            .simultaneousGesture(touchGesture, including: capturesPageInput ? .subviews : .all)
            .onChange(of: viewSize) { _, size in
                zoom = zoom.clamped(viewSize: size, frameSize: frameSize)
            }
            #if os(macOS)
                // ⌘+ / ⌘- step the magnification about the center and ⌘0
                // returns to fit, the Mac zoom keys beside pinch and the
                // double click. Hidden buttons carry the shortcuts; the
                // canvas itself stays the one accessibility element.
                .background { zoomShortcutButtons }
            #endif
            .accessibilityElement(children: capturesPageInput ? .contain : .ignore)
            .accessibilityLabel(Text(label))
            .accessibilityValue(Text(verbatim: zoomValueText))
            .accessibilityAction(named: Text(localized("Fit to screen", table: "Live"))) {
                commit(LiveViewerZoom.fit)
            }
            .accessibilityAction(named: Text(localized("Actual size", table: "Live"))) {
                commit(
                    zoom.zoomed(
                        to: zoom.actualSizeMagnification(viewSize: viewSize, frameSize: frameSize),
                        anchor: CGPoint(x: viewSize.width / 2, y: viewSize.height / 2),
                        viewSize: viewSize,
                        frameSize: frameSize
                    )
                )
            }
    }

    #if os(macOS)
        private var zoomShortcutButtons: some View {
            let center = CGPoint(x: viewSize.width / 2, y: viewSize.height / 2)
            return Group {
                Button(localized("Zoom in", table: "Live")) {
                    commit(stepped(by: 1.25, about: center))
                }
                .keyboardShortcut("+", modifiers: .command)
                .accessibilityIdentifier("live-viewer-zoom-in")
                Button(localized("Zoom in", table: "Live")) {
                    commit(stepped(by: 1.25, about: center))
                }
                .keyboardShortcut("=", modifiers: .command)
                Button(localized("Zoom out", table: "Live")) {
                    commit(stepped(by: 0.8, about: center))
                }
                .keyboardShortcut("-", modifiers: .command)
                .accessibilityIdentifier("live-viewer-zoom-out")
                Button(localized("Fit to screen", table: "Live")) {
                    commit(LiveViewerZoom.fit)
                }
                .keyboardShortcut("0", modifiers: .command)
                .accessibilityIdentifier("live-viewer-zoom-fit")
            }
            .opacity(0)
            .accessibilityHidden(true)
        }

        private func stepped(by factor: CGFloat, about center: CGPoint) -> LiveViewerZoom {
            zoom.zoomed(by: factor, anchor: center, viewSize: viewSize, frameSize: frameSize)
        }
    #endif

    private var zoomTap: some Gesture {
        SpatialTapGesture(count: 2).onEnded { tap in
            commit(zoom.toggled(anchor: tap.location, viewSize: viewSize, frameSize: frameSize))
        }
    }

    private var fitScale: CGFloat {
        liveViewerFitScale(viewSize: viewSize, frameSize: frameSize)
    }

    /// What to draw right now: the committed zoom with the fingers' pinch and
    /// drag folded in by `released`, the rule the commit uses too, so lifting
    /// the fingers lands exactly where the picture already is.
    private var shownZoom: LiveViewerZoom {
        release(of: touch)
    }

    private func release(of touch: LiveViewerTouch) -> LiveViewerZoom {
        zoom.released(
            pinch: touch.magnification, anchor: anchorPoint(touch.anchor), pan: touch.pan,
            viewSize: viewSize, frameSize: frameSize
        )
    }

    /// The scale as VoiceOver reads it: the percent of the frame's own pixels.
    private var zoomValueText: String {
        "\(zoom.scalePercent(viewSize: viewSize, frameSize: frameSize))%"
    }

    /// The pinch and the drag as one gesture: they end together, and the one
    /// commit takes both from the same value, so no order of two fingers
    /// lifting can commit a different picture than the one on screen.
    private var touchGesture: some Gesture {
        SimultaneousGesture(
            MagnifyGesture(minimumScaleDelta: 0.01),
            DragGesture(minimumDistance: 1)
        )
        .updating($touch) { value, state, _ in
            state = touch(from: value)
        }
        .onEnded { value in
            commit(release(of: touch(from: value)))
        }
    }

    private func touch(
        from value: SimultaneousGesture<MagnifyGesture, DragGesture>.Value
    ) -> LiveViewerTouch {
        LiveViewerTouch(
            magnification: value.first?.magnification ?? 1,
            anchor: value.first?.startAnchor ?? .center,
            pan: value.second?.translation ?? .zero
        )
    }

    private func anchorPoint(_ unit: UnitPoint) -> CGPoint {
        CGPoint(x: unit.x * viewSize.width, y: unit.y * viewSize.height)
    }

    /// Commits a gesture's result; Reduce Motion jumps there instead of gliding.
    private func commit(_ next: LiveViewerZoom) {
        if reduceMotion {
            zoom = next
        } else {
            withAnimation(.easeOut(duration: 0.2)) { zoom = next }
        }
    }
}

/// The full-screen viewer's frame: the picture on black between a title bar
/// with the close control and a footer with the stream's age and the zoom
/// readout. The bars sit over soft scrims, so they read on any frame.
struct LiveViewerScreen<Content: View>: View {
    let title: LocalizedStringResource
    let label: LocalizedStringResource
    let frameSize: CGSize
    let captureDate: Date?
    let isPictureVisible: Bool
    var capturesPageInput = false
    @Binding var zoom: LiveViewerZoom
    @ViewBuilder let content: () -> Content

    @Environment(\.dismiss) private var dismiss

    var body: some View {
        GeometryReader { proxy in
            ZStack {
                Color.black
                if isPictureVisible {
                    LiveViewerCanvas(
                        viewSize: proxy.size,
                        frameSize: frameSize,
                        label: label,
                        capturesPageInput: capturesPageInput,
                        zoom: $zoom,
                        content: content
                    )
                } else {
                    content()
                        .frame(maxWidth: 420, maxHeight: 320)
                        .padding(MaxTheme.Spacing.screenMargin)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                scrims
                bars(viewSize: proxy.size)
            }
        }
        // Black runs under the notch and the home indicator; the picture and
        // the bars stay inside the safe area, so no control hides under them.
        .background(Color.black.ignoresSafeArea())
        #if os(iOS)
            .statusBarHidden()
        #endif
    }

    /// The bars' scrims, dark at the top and bottom edges and clear in between.
    private var scrims: some View {
        VStack(spacing: 0) {
            LinearGradient(
                colors: [Color.black.opacity(MaxTheme.Shadow.pictureBarScrimOpacity), .clear],
                startPoint: .top,
                endPoint: .bottom
            )
            .frame(height: 100)
            Spacer(minLength: 0)
            LinearGradient(
                colors: [.clear, Color.black.opacity(MaxTheme.Shadow.pictureBarScrimOpacity)],
                startPoint: .top,
                endPoint: .bottom
            )
            .frame(height: 100)
        }
        .allowsHitTesting(false)
    }

    private func bars(viewSize: CGSize) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                MaxTheme.text(title, style: .sheetTitle, color: .cardText)
                Spacer(minLength: 8)
                closeButton
            }
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            Spacer(minLength: 0)
            HStack(spacing: 8) {
                if let captureDate {
                    liveCaption(captureDate: captureDate)
                }
                Spacer(minLength: 8)
                if isPictureVisible {
                    if capturesPageInput {
                        ownerZoomButton(viewSize: viewSize)
                    } else {
                        zoomReadout(viewSize: viewSize)
                    }
                }
            }
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
        }
        .safeAreaPadding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, 6)
    }

    private var closeButton: some View {
        Button {
            dismiss()
        } label: {
            MaxIcon.close.view(size: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                .frame(
                    width: MaxTheme.Spacing.chromeButtonSize,
                    height: MaxTheme.Spacing.chromeButtonSize
                )
                .background(Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(Text(localized("Close full screen", table: "Shared")))
        #if os(macOS)
            .help(Text(localized("Close full screen", table: "Shared")))
        #endif
    }

    // When the page receives pointer gestures, zoom stays a local button.
    private func ownerZoomButton(viewSize: CGSize) -> some View {
        let title = zoom.isAtFit ? localized("Actual size", table: "Live") : localized("Fit to screen", table: "Live")
        return Button {
            zoom = zoom.toggled(
                anchor: CGPoint(x: viewSize.width / 2, y: viewSize.height / 2),
                viewSize: viewSize, frameSize: frameSize
            )
        } label: {
            MaxTheme.text(title, style: .caption, color: .cardText)
                .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityIdentifier("live-owner-zoom")
    }

    /// The scale the owner is looking at: the hint at fit, the percent of the
    /// frame's own pixels once zoomed, so "100%" is always the same picture.
    @ViewBuilder
    private func zoomReadout(viewSize: CGSize) -> some View {
        if zoom.isAtFit {
            MaxTheme.text(zoomHint, style: .caption, color: .cardText)
        } else {
            MaxTheme.verbatim(
                "\(zoom.scalePercent(viewSize: viewSize, frameSize: frameSize))%",
                style: .caption,
                color: .cardText
            )
        }
    }

    private var zoomHint: LocalizedStringResource {
        #if os(macOS)
            localized("Double click for 100%", table: "Live")
        #else
            localized("Double tap for 100%", table: "Live")
        #endif
    }

    private func liveCaption(captureDate: Date) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            HStack(spacing: 6) {
                Circle()
                    .fill(MaxTheme.ColorToken.statusGreen.color)
                    .frame(width: 8, height: 8)
                MaxTheme.text(localized("Live", table: "Live"), style: .caption, color: .cardText)
                MaxTheme.verbatim(
                    liveFrameAgeText(captureDate: captureDate, now: context.date, locale: .current),
                    style: .caption,
                    color: .cardText
                )
            }
        }
    }
}
