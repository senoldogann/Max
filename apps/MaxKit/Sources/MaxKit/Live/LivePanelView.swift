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

/// The Browser / Desktop picker over the two live streams. Switching away
/// from a stream stops it: the hidden view disappears, and disappearing is
/// what sends stop to the engine. The choice is the caller's, so the Mac
/// inspector's status line and buttons under the panel name the stream the
/// owner picked, and the viewer window opens on the same one.
public struct LivePanelView: View {
    private let browser: LiveViewModel
    private let desktop: DesktopLiveViewModel
    @Binding private var choice: LiveStreamChoice
    /// False where the caller draws its own status line and control
    /// buttons under the panel (the Mac inspector).
    private let showsCaptionAndControls: Bool
    /// A double click on the picture, where the caller offers a separate
    /// viewer window (the Mac inspector's "Expand").
    private let onExpand: (() -> Void)?

    public init(
        browser: LiveViewModel,
        desktop: DesktopLiveViewModel,
        choice: Binding<LiveStreamChoice>,
        showsCaptionAndControls: Bool = true,
        onExpand: (() -> Void)? = nil
    ) {
        self.browser = browser
        self.desktop = desktop
        self._choice = choice
        self.showsCaptionAndControls = showsCaptionAndControls
        self.onExpand = onExpand
    }

    public var body: some View {
        // No title: the Mac inspector's segmented bar already names the panel.
        VStack(alignment: .leading, spacing: 12) {
            Picker(localized("Live view"), selection: $choice) {
                MaxTheme.text(localized("Browser"), style: .body)
                    .tag(LiveStreamChoice.browser)
                MaxTheme.text(localized("Desktop"), style: .body)
                    .tag(LiveStreamChoice.desktop)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            picture
        }
        // No height of its own: the caller decides what sits under the
        // picture (the inspector's status line and buttons, the viewer's
        // empty space) instead of the panel floating in the middle.
        .frame(maxWidth: .infinity, alignment: .top)
    }

    /// The picked stream's picture. The double-click-to-expand gesture
    /// exists only where the caller offers a viewer window, so it never
    /// sits over the owner's own taps into a held page elsewhere.
    @ViewBuilder
    private var picture: some View {
        let stream = Group {
            switch choice {
            case .browser:
                LiveBrowserView(
                    model: browser, showsCaptionAndControls: showsCaptionAndControls
                )
                .frame(maxWidth: .infinity)
            case .desktop:
                LiveDesktopView(model: desktop, showsCaption: showsCaptionAndControls)
            }
        }
        if let onExpand {
            stream.onTapGesture(count: 2) { onExpand() }
        } else {
            stream
        }
    }
}

/// Hosts the model's `AVSampleBufferDisplayLayer` on either platform.
struct DesktopDisplayLayerView {
    let layer: AVSampleBufferDisplayLayer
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
    }
}

/// Keeps the display layer filling the view as the inspector resizes.
final class DesktopHostView: NSView {
    var displayLayer: AVSampleBufferDisplayLayer? {
        didSet {
            wantsLayer = true
            layer = displayLayer
            needsLayout = true
        }
    }

    override func layout() {
        super.layout()
        displayLayer?.frame = bounds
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
    }

    func sizeThatFits(
        _ proposal: ProposedViewSize, uiView: DesktopHostView, context: Context
    ) -> CGSize? {
        guard let width = proposal.width else { return nil }
        return CGSize(width: width, height: width * 10 / 16)
    }
}

/// Keeps the display layer filling the view as the sheet resizes.
final class DesktopHostView: UIView {
    var displayLayer: AVSampleBufferDisplayLayer? {
        didSet {
            oldValue?.removeFromSuperlayer()
            if let displayLayer {
                layer.addSublayer(displayLayer)
            }
            setNeedsLayout()
        }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        displayLayer?.frame = bounds
    }
}
#endif
