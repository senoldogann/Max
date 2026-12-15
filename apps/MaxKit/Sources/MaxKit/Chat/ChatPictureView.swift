import Foundation
import ImageIO
import SwiftUI

/// Fetches one picture's bytes by attachment id. The chat screen
/// passes it only while the engine lists the `attachments` version
/// feature; without it a picture is its placeholder, and no request
/// is made (task 623).
public typealias ChatPictureLoader = (String) async throws -> Data

/// One picture in a chat bubble, on the iPhone and in the Mac chat
/// column alike: the same shared view, wider on the Mac. A tap opens
/// it large (`ChatPictureViewer`), where it can be shared or saved.
///
/// The placeholder keeps the picture's own shape from the size the
/// engine sent, so the transcript does not jump as bytes arrive. A
/// picture that cannot load says so and offers another try; it never
/// leaves a silent hole in the reply.
public struct ChatPictureView: View {
    private let picture: ChatPicture
    private let loader: ChatPictureLoader?

    @State private var data: Data?
    @State private var image: CGImage?
    @State private var failed = false
    @State private var attempt = 0
    @State private var showingViewer = false

    public init(picture: ChatPicture, loader: ChatPictureLoader?) {
        self.picture = picture
        self.loader = loader
    }

    /// The widest a picture draws in its bubble: the reply's content
    /// on the iPhone, a step larger in the Mac's reading column.
    private var maxWidth: CGFloat {
        #if os(macOS)
            return 360
        #else
            return 280
        #endif
    }

    private var maxHeight: CGFloat {
        #if os(macOS)
            return 420
        #else
            return 340
        #endif
    }

    public var body: some View {
        Group {
            if let image, let data {
                Button {
                    showingViewer = true
                } label: {
                    Image(decorative: image, scale: 1)
                        .resizable()
                        .scaledToFit()
                        .frame(maxWidth: maxWidth, maxHeight: maxHeight)
                        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                        .overlay {
                            RoundedRectangle(cornerRadius: 14, style: .continuous)
                                .strokeBorder(
                                    MaxTheme.ColorToken.separator.color, lineWidth: 1
                                )
                        }
                        .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                }
                .buttonStyle(MaxPressedOpacityStyle())
                .accessibilityLabel(Text(localized("Picture")))
                .accessibilityHint(Text(localized("Opens the picture large")))
                .accessibilityIdentifier("chat-message-picture")
                .sheet(isPresented: $showingViewer) {
                    ChatPictureViewer(picture: picture, image: image, data: data)
                }
            } else if failed {
                placeholder {
                    VStack(spacing: 8) {
                        Image(systemName: "photo")
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                            .accessibilityHidden(true)
                        MaxTheme.text(
                            localized("Picture could not be loaded"),
                            style: .caption, color: .textSecondary
                        )
                        Button {
                            failed = false
                            attempt += 1
                        } label: {
                            Text(localized("Try again"))
                        }
                        .accessibilityIdentifier("chat-message-picture-retry")
                    }
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("chat-message-picture-failed")
            } else {
                placeholder {
                    if loader == nil {
                        // No loader, no request coming: a still
                        // glyph, not a spinner that never ends.
                        Image(systemName: "photo")
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    } else {
                        ProgressView()
                            .controlSize(.small)
                    }
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(localized("Picture")))
                .accessibilityIdentifier("chat-message-picture-loading")
            }
        }
        // The loader's arrival is part of the task's identity: a
        // picture painted from cached history before the version
        // check loads when the feature lands, without a retry tap.
        .task(id: "\(attempt)-\(loader != nil)") { await load() }
    }

    /// The picture's shape before its bytes arrive, or when they
    /// cannot: a quiet fill inside the bubble, the content centred.
    private func placeholder<Content: View>(
        @ViewBuilder content: () -> Content
    ) -> some View {
        let size = chatPictureSize(
            aspectRatio: picture.aspectRatio,
            maxWidth: Double(maxWidth),
            maxHeight: Double(maxHeight)
        )
        return ZStack {
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(MaxTheme.ColorToken.surfaceMuted.color)
            content()
        }
        .frame(width: size.width, height: size.height)
    }

    /// Loads the bytes once per attempt. Without a loader (the
    /// engine does not list `attachments`, or the version check has
    /// not answered yet) the placeholder stands and nothing is
    /// requested; the screen rebuilds this view with a loader when
    /// the feature arrives, and the task runs again.
    private func load() async {
        guard data == nil, let loader else { return }
        do {
            let bytes = try await loader(picture.id)
            guard !Task.isCancelled else { return }
            guard let decoded = decodeChatPicture(bytes) else {
                failed = true
                return
            }
            data = bytes
            image = decoded
        } catch is CancellationError {
            return
        } catch {
            if !Task.isCancelled {
                failed = true
            }
        }
    }
}

/// Decodes a picture's bytes into a `CGImage`. Returns nil when the
/// payload is not a decodable image. The pixels decode here, not at
/// draw time, as the live view's frames do.
func decodeChatPicture(_ data: Data) -> CGImage? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else {
        return nil
    }
    let options = [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
    return CGImageSourceCreateImageAtIndex(source, 0, options)
}
