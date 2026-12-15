import Foundation
import SwiftUI

/// A bubble picture opened large (task 623): the picture on black,
/// as the live viewer's picture sits, with a close circle and a
/// share circle over it. Full screen on the iPhone; on the Mac a
/// sheet sized to the window, not to the picture's pixels, that `Esc`
/// closes. Sharing is how the picture saves: the system sheet offers
/// Save Image on the iPhone and the save and share services on the
/// Mac, as it does for any attachment.
///
/// The bubble's thumbnail shows at once; the viewer then reads the
/// bytes through the loader (the session's cache, so normally no
/// request) and decodes its own full-size copy off the main actor,
/// held only while the viewer is open. The share file is written
/// off the main actor too, under its own per-picture folder, and
/// deleted when the viewer closes.
///
/// Pinch zooms, a drag pans while zoomed, and a double tap toggles
/// between fit and twice fit. VoiceOver gets the picture as one
/// element with the bubble's words and its zoom action, plus the
/// two controls by their labels.
struct ChatPictureViewer: View {
    let picture: ChatPicture
    let preview: CGImage?
    let loader: ChatPictureLoader?
    let label: LocalizedStringResource

    @Environment(\.dismiss) private var dismiss
    @State private var full: CGImage?
    @State private var scale: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var fileURL: URL?
    @GestureState private var pinch: CGFloat = 1
    @GestureState private var drag: CGSize = .zero

    var body: some View {
        ZStack {
            Color.black
                .ignoresSafeArea()
            if let shown = full ?? preview {
                zoomable(shown)
            } else {
                ProgressView()
                    .tint(.white)
                    .accessibilityIdentifier("chat-picture-viewer")
            }
        }
        .overlay(alignment: .top) { bar }
        #if os(macOS)
            .frame(minWidth: 480, idealWidth: 720, minHeight: 360, idealHeight: 560)
        #endif
        .task { await loadFull() }
        .onDisappear {
            if let fileURL {
                removeChatPictureShareFile(fileURL)
            }
        }
    }

    private func zoomable(_ image: CGImage) -> some View {
        Image(decorative: image, scale: 1)
            .resizable()
            .scaledToFit()
            .scaleEffect(scale * pinch)
            .offset(
                x: offset.width + drag.width,
                y: offset.height + drag.height
            )
            .gesture(zoomGesture)
            .simultaneousGesture(panGesture)
            .onTapGesture(count: 2) { toggleZoom() }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(label))
            .accessibilityAddTraits(.isImage)
            .accessibilityZoomAction { action in
                setScale(chatPictureScale(stepping: scale, zoomIn: action.direction == .zoomIn))
            }
            .accessibilityIdentifier("chat-picture-viewer")
    }

    /// The close and share circles over the picture's top corners,
    /// on the translucent discs the live picture's controls use.
    private var bar: some View {
        HStack {
            Button {
                dismiss()
            } label: {
                disc(.close)
            }
            .buttonStyle(MaxPressedOpacityStyle())
            .keyboardShortcut(.cancelAction)
            .accessibilityLabel(Text(localized("Close", table: "Shared")))
            .accessibilityIdentifier("chat-picture-close")
            Spacer()
            if let fileURL {
                ShareLink(item: fileURL) {
                    disc(MaxIcon.share)
                }
                .buttonStyle(MaxPressedOpacityStyle())
                .accessibilityLabel(Text(localized("Share", table: "Chat")))
                .accessibilityIdentifier("chat-picture-share")
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    private func disc(_ icon: MaxIcon) -> some View {
        icon.view(size: 16)
            .foregroundStyle(MaxTheme.ColorToken.cardText.color)
            .frame(
                width: MaxTheme.Spacing.chromeButtonSize,
                height: MaxTheme.Spacing.chromeButtonSize
            )
            .background(
                Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                in: Circle()
            )
            .contentShape(Circle())
    }

    private var zoomGesture: some Gesture {
        MagnifyGesture()
            .updating($pinch) { value, state, _ in
                state = value.magnification
            }
            .onEnded { value in
                setScale(chatPictureScale(afterPinch: scale, magnification: value.magnification))
            }
    }

    private var panGesture: some Gesture {
        DragGesture()
            .updating($drag) { value, state, _ in
                state = scale > 1 ? value.translation : .zero
            }
            .onEnded { value in
                guard scale > 1 else { return }
                offset = CGSize(
                    width: offset.width + value.translation.width,
                    height: offset.height + value.translation.height
                )
            }
    }

    private func toggleZoom() {
        setScale(scale > 1 ? 1 : 2)
    }

    private func setScale(_ newValue: CGFloat) {
        scale = newValue
        if newValue == 1 {
            offset = .zero
        }
    }

    /// Reads the bytes once the viewer opens, then decodes the
    /// full-size picture and writes the share file, both off the main
    /// actor. A viewer closed meanwhile keeps neither.
    private func loadFull() async {
        guard let loader, let bytes = try? await loader(picture.id) else { return }
        guard !Task.isCancelled else { return }
        let decoded = await downsampleChatPicture(
            bytes, maxPixelSize: chatPictureViewerMaxPixelSize
        )
        let url = await writeChatPictureShareFile(bytes, id: picture.id, name: picture.name)
        guard !Task.isCancelled else {
            if let url {
                removeChatPictureShareFile(url)
            }
            return
        }
        if let decoded {
            full = decoded
        }
        fileURL = url
    }
}

/// The viewer's zoom after a pinch ends: the pinch applied, kept
/// between fit (1) and four times fit.
func chatPictureScale(afterPinch scale: CGFloat, magnification: CGFloat) -> CGFloat {
    min(4, max(1, scale * magnification))
}

/// The viewer's zoom after one VoiceOver zoom step: twice or half the
/// current zoom, kept between fit (1) and four times fit.
func chatPictureScale(stepping scale: CGFloat, zoomIn: Bool) -> CGFloat {
    zoomIn ? min(4, scale * 2) : max(1, scale / 2)
}
