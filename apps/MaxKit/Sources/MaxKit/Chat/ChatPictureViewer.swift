import Foundation
import SwiftUI

/// A bubble picture opened large (task 623): the picture on black,
/// as the live viewer's picture sits, with a close circle and a
/// share circle over it. Sharing is how the picture saves: the
/// system sheet offers Save Image on the iPhone and the save and
/// share services on the Mac, as it does for any attachment.
///
/// Pinch zooms, a drag pans while zoomed, and a double tap toggles
/// between fit and twice fit. VoiceOver gets the picture as one
/// element with the same words the bubble used, plus the two
/// controls by their labels.
struct ChatPictureViewer: View {
    let picture: ChatPicture
    let image: CGImage
    let data: Data

    @Environment(\.dismiss) private var dismiss
    @State private var scale: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var fileURL: URL?
    @GestureState private var pinch: CGFloat = 1
    @GestureState private var drag: CGSize = .zero

    var body: some View {
        ZStack {
            Color.black
                .ignoresSafeArea()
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
                .accessibilityLabel(Text(localized("Picture")))
                .accessibilityIdentifier("chat-picture-viewer")
        }
        .overlay(alignment: .top) { bar }
        .presentationDetents([.large])
        .task { writeShareFile() }
    }

    /// The close and share circles over the picture's top corners,
    /// on the translucent discs the live picture's controls use.
    private var bar: some View {
        HStack {
            control(icon: .close, label: localized("Close"), identifier: "chat-picture-close") {
                dismiss()
            }
            Spacer()
            if let fileURL {
                ShareLink(item: fileURL) {
                    disc(MaxIcon.share)
                }
                .buttonStyle(MaxPressedOpacityStyle())
                .accessibilityLabel(Text(localized("Share")))
                .accessibilityIdentifier("chat-picture-share")
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
    }

    private func control(
        icon: MaxIcon,
        label: LocalizedStringResource,
        identifier: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            disc(icon)
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(Text(label))
        .accessibilityIdentifier(identifier)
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
                scale = min(4, max(1, scale * value.magnification))
                if scale == 1 {
                    offset = .zero
                }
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
        if scale > 1 {
            scale = 1
            offset = .zero
        } else {
            scale = 2
        }
    }

    /// The bytes as a file the share sheet can hand on, under the
    /// name the engine stored (`drawing.png` for a drawn picture).
    /// A name is never a path: separators come out before it joins
    /// the temporary directory.
    private func writeShareFile() {
        let name = picture.name.replacingOccurrences(of: "/", with: "-")
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent(name.isEmpty ? "drawing.png" : name)
        do {
            try data.write(to: url, options: .atomic)
            fileURL = url
        } catch {
            // No file, no share circle: the picture itself still
            // shows, and closing is never blocked by a share that
            // could not be prepared.
            fileURL = nil
        }
    }
}
