import AVFoundation
import SwiftUI

#if os(macOS)
import AppKit
#else
import UIKit
#endif

extension EnvironmentValues {
    /// True while a live view outside the chat shows the stream (the
    /// Mac inspector's Live segment): the chat's live card then stands
    /// down, so the frame shows in one place at a time (decision 3319).
    @Entry public var maxLiveViewShownElsewhere = false
}

/// Which live stream a panel shows.
public enum LiveStreamChoice: String, CaseIterable, Identifiable, Sendable {
    case browser
    case desktop

    public var id: String { rawValue }
}

/// The Browser / Desktop picker. Merely choosing a surface doesn't start
/// its stream, except in the full viewer, which is opened to watch. A
/// current chat can lend its browser frame without another subscription.
/// Leaving an explicitly opened stream removes its owner. The selection is
/// the caller's (`LivePanelSelection`), so the Mac inspector's status line
/// and buttons under the panel name the picture it shows.
public struct LivePanelView: View {
    private let browser: LiveViewModel
    private let desktop: DesktopLiveViewModel
    private let chatBrowser: LiveViewModel?
    @Binding private var selection: LivePanelSelection
    /// False where the caller draws its own status line and control
    /// buttons under the panel (the Mac inspector).
    private let showsCaptionAndControls: Bool
    /// The one expand path, where the caller offers a separate viewer
    /// window (the Mac inspector's "Expand"): the picture's double click
    /// and its expand control call it instead of opening a sheet, so the
    /// Mac never has two viewers for one picture (`docs/mac-design.md`).
    private let onExpand: (() -> Void)?

    public init(
        browser: LiveViewModel,
        desktop: DesktopLiveViewModel,
        selection: Binding<LivePanelSelection>,
        chatBrowser: LiveViewModel? = nil,
        showsCaptionAndControls: Bool = true,
        onExpand: (() -> Void)? = nil
    ) {
        self.browser = browser
        self.desktop = desktop
        self._selection = selection
        self.chatBrowser = chatBrowser
        self.showsCaptionAndControls = showsCaptionAndControls
        self.onExpand = onExpand
    }

    public var body: some View {
        // No title: the Mac inspector's segmented bar already names the panel.
        VStack(alignment: .leading, spacing: 12) {
            Picker(
                localized("Live view", table: "Live"),
                selection: Binding(get: { selection.choice }, set: { selection.select($0) })
            ) {
                MaxTheme.text(localized("Browser", table: "Shared"), style: .body)
                    .tag(LiveStreamChoice.browser)
                MaxTheme.text(localized("Desktop", table: "Shared"), style: .body)
                    .tag(LiveStreamChoice.desktop)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .accessibilityIdentifier("inspector-live-source")
            switch selection.presentation(hasChatBrowser: chatBrowser != nil) {
            case .preview:
                previewEmptyState
            case .browser:
                LiveBrowserView(
                    model: browser, showsCaptionAndControls: showsCaptionAndControls,
                    onExpand: onExpand
                )
                .frame(maxWidth: .infinity)
            case .chatBrowser:
                if let chatBrowser {
                    LiveBrowserView(
                        model: chatBrowser, managesStream: false,
                        showsCaptionAndControls: showsCaptionAndControls, onExpand: onExpand
                    )
                    .frame(maxWidth: .infinity)
                }
                openButton
            case .desktop:
                LiveDesktopView(
                    model: desktop, showsCaption: showsCaptionAndControls, onExpand: onExpand
                )
            }
        }
        // No height of its own: the caller decides what sits under the
        // picture (the inspector's status line and buttons, the viewer's
        // empty space) instead of the panel floating in the middle.
        .frame(maxWidth: .infinity, alignment: .top)
    }

    /// Before the owner asks for a picture: the calm centred empty
    /// state of the other inspector segments, filling the panel under
    /// the source switch (task 795). The switch stays: it picks what
    /// the action opens, and the action keeps its identifiers.
    private var previewEmptyState: some View {
        return VStack(spacing: 0) {
            MaxIcon.monitor.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(width: MaxStateMetrics.iconCircle, height: MaxStateMetrics.iconCircle)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(localized("Nothing live yet", table: "Live"), style: .rowTitle)
                .multilineTextAlignment(.center)
                .padding(.top, 16)
            openButton
                .padding(.top, 20)
        }
        .frame(maxWidth: MaxStateMetrics.textWidth)
        .frame(maxWidth: .infinity, minHeight: 400)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("inspector-live-empty")
    }

    private var openButton: some View {
        let browserSelected = selection.choice == .browser
        return Button {
            selection.open()
        } label: {
            MaxTheme.text(
                browserSelected
                    ? localized("Open browser", table: "Shared")
                    : localized("Show desktop", table: "Live"),
                style: .namePill, color: .textPrimary
            )
            .padding(.horizontal, 20)
            .frame(minHeight: MaxTheme.Spacing.minTouchTarget)
            .maxGlassSurface(Capsule(), fill: .surfaceMuted)
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityIdentifier(browserSelected ? "inspector-open-browser" : "inspector-show-desktop")
    }
}

/// Hosts the model's `AVSampleBufferDisplayLayer` on either platform.
struct DesktopDisplayLayerView {
    let layer: AVSampleBufferDisplayLayer
    /// The stream's width over its height, for a layout that only proposes a
    /// width: the phone sizes the frame from this instead of assuming 16:10,
    /// which a 16:9 Mac display does not fill.
    let aspectRatio: CGFloat
}

#if os(macOS)
extension DesktopDisplayLayerView: NSViewRepresentable {
    func makeNSView(context: Context) -> DesktopHostView {
        let view = DesktopHostView()
        view.displayLayer = layer
        return view
    }

    func updateNSView(_ view: DesktopHostView, context: Context) {
        view.displayLayer = layer
        view.attachIfNeeded()
    }

    /// Hands the layer back when this host goes away, so the next host, the
    /// card's or the full-screen viewer's, can take it without a stale owner.
    static func dismantleNSView(_ view: DesktopHostView, coordinator: ()) {
        view.displayLayer = nil
    }
}

/// Keeps the display layer filling the view as the inspector resizes.
final class DesktopHostView: NSView {
    var displayLayer: AVSampleBufferDisplayLayer? {
        didSet {
            // SwiftUI updates a representable on every layout pass: only a
            // real change of owner re-parents the layer.
            guard oldValue !== displayLayer else { return }
            // The layer may already belong to another host by now: the card
            // takes it back before the viewer's host is dismantled. Only a
            // layer that is still ours is removed.
            if let oldValue, oldValue.superlayer === layer {
                oldValue.removeFromSuperlayer()
            }
            attachIfNeeded()
        }
    }

    /// Takes the layer back when another host took it, so a card re-rendered
    /// while the viewer closes does not stay black.
    func attachIfNeeded() {
        wantsLayer = true
        guard let displayLayer, let layer, displayLayer.superlayer !== layer else { return }
        layer.addSublayer(displayLayer)
        needsLayout = true
    }

    override func layout() {
        super.layout()
        // A plain sublayer animates a frame change; a resize must not glide.
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        displayLayer?.frame = bounds
        CATransaction.commit()
    }
}
#else
extension DesktopDisplayLayerView: UIViewRepresentable {
    func makeUIView(context: Context) -> DesktopHostView {
        let view = DesktopHostView()
        view.displayLayer = layer
        return view
    }

    func updateUIView(_ view: DesktopHostView, context: Context) {
        view.displayLayer = layer
        view.attachIfNeeded()
    }

    func sizeThatFits(
        _ proposal: ProposedViewSize, uiView: DesktopHostView, context: Context
    ) -> CGSize? {
        // A layout that already proposed a height, as the full-screen viewer
        // does, has decided the size: only a width-only proposal needs an
        // aspect ratio here.
        guard let width = proposal.width, proposal.height == nil, aspectRatio > 0 else {
            return nil
        }
        return CGSize(width: width, height: width / aspectRatio)
    }

    /// Hands the layer back when this host goes away, so the next host, the
    /// card's or the full-screen viewer's, can take it without a stale owner.
    static func dismantleUIView(_ view: DesktopHostView, coordinator: ()) {
        view.displayLayer = nil
    }
}

/// Keeps the display layer filling the view as the sheet resizes.
final class DesktopHostView: UIView {
    var displayLayer: AVSampleBufferDisplayLayer? {
        didSet {
            // SwiftUI updates a representable on every layout pass: only a
            // real change of owner re-parents the layer.
            guard oldValue !== displayLayer else { return }
            // The layer may already belong to another host by now: the card
            // takes it back before the viewer's host is dismantled. Only a
            // layer that is still ours is removed.
            if let oldValue, oldValue.superlayer === layer {
                oldValue.removeFromSuperlayer()
            }
            attachIfNeeded()
        }
    }

    /// Takes the layer back when another host took it, so a card re-rendered
    /// while the viewer closes does not stay black.
    func attachIfNeeded() {
        guard let displayLayer, displayLayer.superlayer !== layer else { return }
        layer.addSublayer(displayLayer)
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        displayLayer?.frame = bounds
        CATransaction.commit()
    }
}
#endif
