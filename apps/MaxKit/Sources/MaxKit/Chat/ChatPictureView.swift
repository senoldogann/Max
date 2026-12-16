import Foundation
import ImageIO
import SwiftUI

/// Fetches one picture's bytes by attachment id. The chat screen
/// passes it only while the engine lists the `attachments` version
/// feature; without it a picture is its placeholder, and no request
/// is made (task 623).
public typealias ChatPictureLoader = @MainActor @Sendable (String) async throws -> Data

/// Only the owner's photos wrap. Pictures in Max's replies remain
/// individual rows at the original reply size.
struct ChatMessagePictures: View {
    let pictures: [ChatPicture]
    let role: ChatMessage.Role
    let loader: ChatPictureLoader?

    var body: some View {
        if role.isOwner {
            ChatPictureFlow { pictureViews }
        } else {
            pictureViews
        }
    }

    private var pictureViews: some View {
        ForEach(Array(pictures.enumerated()), id: \.element.id) { position, picture in
            ChatPictureView(
                picture: picture, position: position, count: pictures.count, loader: loader, role: role
            )
        }
    }
}

/// One picture in a chat message, on the iPhone and in the Mac chat
/// column alike: the same shared view; a reply's picture is wider
/// on the Mac, the owner's tile the same 160 pt square (task 903). A tap opens
/// it large (`ChatPictureViewer`), where it can be shared or saved;
/// a right-click on the Mac, or a long press on the iPhone, offers
/// Open and Copy.
///
/// The placeholder keeps the picture's own shape from the size the
/// engine sent and is laid out in the same box as the loaded picture
/// (`ChatPictureFrame`), so the transcript does not jump as bytes
/// arrive. Only a thumbnail sized for the bubble is decoded, off the
/// main actor; the bytes themselves stay in the session's cache, not
/// in the view. A picture that cannot load says so and offers another
/// try; it never leaves a silent hole in the reply.
public struct ChatPictureView: View {
    private let picture: ChatPicture
    private let position: Int
    private let count: Int
    private let loader: ChatPictureLoader?
    private let role: ChatMessage.Role

    @Environment(\.displayScale) private var displayScale
    @State private var image: CGImage?
    @State private var failed = false
    @State private var attempt = 0
    @State private var showingViewer = false

    /// `position` is the picture's place among the message's
    /// `count` pictures, from 0, so VoiceOver can tell them apart.
    public init(
        picture: ChatPicture, position: Int = 0, count: Int = 1, loader: ChatPictureLoader?,
        role: ChatMessage.Role = .assistant
    ) {
        self.picture = picture
        self.position = position
        self.count = count
        self.loader = loader
        self.role = role
    }

    private var pictureFrame: ChatPictureFrame {
        let width = image?.width ?? picture.width
        let height = image?.height ?? picture.height
        if role.isOwner {
            return .sentPhoto(pixelWidth: width, pixelHeight: height)
        }
        return .reply(aspectRatio: pictureAspectRatio(width: width, height: height) ?? picture.aspectRatio)
    }

    /// Enlarge a tiny photo's tap area, not the photo itself.
    private var tapMinimum: CGFloat? {
        role.isOwner ? MaxTheme.Spacing.chromeButtonSize : nil
    }

    /// "Picture", or "Picture 2 of 3" when the message has several.
    private var spokenLabel: LocalizedStringResource {
        count > 1 ? localized("Picture \(position + 1) of \(count)", table: "Chat") : localized("Picture", table: "Chat")
    }

    public var body: some View {
        content
            // The loader's arrival is part of the task's identity: a
            // picture painted from cached history before the version
            // check loads when the feature lands, without a retry tap.
            .task(id: "\(attempt)-\(loader != nil)") { await load() }
            #if os(iOS)
                .fullScreenCover(isPresented: $showingViewer) { viewer }
            #else
                .sheet(isPresented: $showingViewer) { viewer }
            #endif
    }

    @ViewBuilder
    private var content: some View {
        if let image {
            loaded(image)
        } else if failed {
            failedState
        } else {
            loadingState
        }
    }

    private var viewer: some View {
        ChatPictureViewer(picture: picture, preview: image, loader: loader, label: spokenLabel)
    }

    private func loaded(_ image: CGImage) -> some View {
        let corners = RoundedRectangle(cornerRadius: 14, style: .continuous)
        return Button {
            showingViewer = true
        } label: {
            pictureFrame {
                Image(decorative: image, scale: 1)
                    .resizable()
            }
            .clipShape(corners)
            .overlay {
                corners.strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .frame(minWidth: tapMinimum, minHeight: tapMinimum)
            .contentShape(corners)
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .contextMenu {
            Button { showingViewer = true } label: { Text(localized("Open picture", table: "Chat")) }
            if loader != nil {
                Button { copyPicture() } label: { Text(localized("Copy picture", table: "Chat")) }
            }
        }
        .accessibilityLabel(Text(spokenLabel))
        .accessibilityHint(Text(localized("Opens the picture large", table: "Chat")))
        .accessibilityIdentifier("chat-message-picture")
    }

    /// The failed state: the picture's box as a floor, the words and
    /// the retry over it. Its height grows past the box when the text
    /// is large, so Try again stays reachable at any Dynamic Type size.
    private var failedState: some View {
        ZStack {
            pictureFrame {
                Color.clear
            }
            VStack(spacing: 8) {
                Image(systemName: "photo")
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                MaxTheme.text(
                    localized("Picture could not be loaded", table: "Chat"),
                    style: .caption, color: .textSecondary
                )
                Button {
                    failed = false
                    attempt += 1
                } label: {
                    Text(localized("Try again", table: "Shared"))
                }
                .maxPointerCursor()
                .accessibilityIdentifier("chat-message-picture-retry")
            }
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .padding(12)
        }
        .background(fill)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("chat-message-picture-failed")
    }

    /// The picture's shape before its bytes arrive: a quiet fill in
    /// the same box the loaded picture takes, the content centred.
    private var loadingState: some View {
        pictureFrame {
            ZStack {
                fill
                if loader == nil {
                    // No loader, no request coming: a still glyph,
                    // not a spinner that never ends.
                    Image(systemName: "photo")
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                } else {
                    ProgressView()
                        .controlSize(.small)
                }
            }
        }
        .clipped()
        .frame(minWidth: tapMinimum, minHeight: tapMinimum)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(spokenLabel))
        .accessibilityIdentifier("chat-message-picture-loading")
    }

    private var fill: some View {
        RoundedRectangle(cornerRadius: 14, style: .continuous)
            .fill(MaxTheme.ColorToken.surfaceMuted.color)
    }

    /// Loads once per attempt: the bytes from the loader (the
    /// session's cache when it has them), then a thumbnail sized for
    /// the bubble, decoded off the main actor. The bytes are dropped
    /// here; only the thumbnail stays with the view. Without a loader
    /// (the engine does not list `attachments`, or the version check
    /// has not answered yet) the placeholder stands and nothing is
    /// requested; the screen rebuilds this view with a loader when
    /// the feature arrives, and the task runs again.
    private func load() async {
        guard image == nil, let loader else { return }
        let maxPixelSize = role.isOwner
            ? sentPhotoThumbnailPixels(scale: displayScale)
            : chatPictureThumbnailPixelSize(
                aspectRatio: picture.knownAspectRatio,
                maxWidth: pictureFrame.maxWidth, maxHeight: pictureFrame.maxHeight,
                scale: Double(displayScale)
            )
        do {
            let bytes = try await loader(picture.id)
            guard !Task.isCancelled else { return }
            let decoded = await downsampleChatPicture(bytes, maxPixelSize: maxPixelSize)
            guard !Task.isCancelled else { return }
            guard let decoded else {
                failed = true
                return
            }
            image = decoded
        } catch is CancellationError {
            return
        } catch {
            if !Task.isCancelled {
                failed = true
            }
        }
    }

    /// Copies the picture's full bytes, not the bubble's thumbnail.
    private func copyPicture() {
        guard let loader else { return }
        let id = picture.id
        Task {
            guard let bytes = try? await loader(id) else { return }
            copyImageToClipboard(bytes)
        }
    }
}
