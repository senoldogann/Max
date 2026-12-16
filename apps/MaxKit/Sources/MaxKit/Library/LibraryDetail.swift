import SwiftUI
#if canImport(Accessibility)
    import Accessibility
#endif
#if os(iOS)
    import Photos
    import UIKit
#else
    import AppKit
#endif

/// One library item's detail (task 863): preview, name and caption
/// facts, and the actions — Go to chat first, then Share and Save
/// to Photos (iPhone media) or Show in Finder (Mac). The preview
/// opens the viewer. The file is fetched only when an action needs
/// it, so opening a large video's detail downloads nothing.
struct LibraryDetail: View {
    let item: LibraryEntry
    let loader: AttachmentLoader
    let onOpenConversation: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var picture: CGImage?
    @State private var viewingImage = false
    @State private var viewingVideo = false
    @State private var shareURL: URL?
    @State private var videoLease: VideoFileLease?
    @State private var isPreparing = false
    @State private var isSaving = false
    @State private var caption: String?
    #if os(iOS)
        @State private var isSharing = false
    #endif

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                closeRow
                preview
                MaxTheme.verbatim(item.name, style: .rowTitle)
                    .padding(.top, 16)
                MaxTheme.verbatim(item.captionText, style: .caption, color: .textSecondary)
                    .padding(.top, 3)
                if let caption {
                    MaxTheme.verbatim(caption, style: .caption, color: .textSecondary)
                        .padding(.top, 8)
                }
                actions
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityIdentifier("library-detail")
        #if os(macOS)
            .frame(minWidth: 420, minHeight: 520)
        #endif
        .task(id: "\(item.id)|\(loader.isAvailable)") { await loadPreview() }
        #if os(macOS)
            // The engine is on this Mac, so preparing the file for
            // Share and Show in Finder costs a local copy, not a
            // download; the iPhone prepares on the action instead.
            .task(id: loader.isAvailable) {
                if loader.isAvailable { _ = await preparedFile() }
            }
        #endif
        .onDisappear {
            if let shareURL { removeAttachmentTempFile(shareURL) }
            videoLease?.release()
        }
        #if os(iOS)
            .fullScreenCover(isPresented: $viewingImage) {
                MediaViewer(attachment: item.chatAttachment, loader: loader)
            }
            .fullScreenCover(isPresented: $viewingVideo) {
                VideoViewer(attachment: item.chatAttachment, loader: loader, startTime: 0, forceRefresh: false)
            }
            .sheet(isPresented: $isSharing) {
                if let shareURL { LibraryShareSheet(url: shareURL) }
            }
        #else
            .sheet(isPresented: $viewingImage) {
                MediaViewer(attachment: item.chatAttachment, loader: loader)
            }
            .sheet(isPresented: $viewingVideo) {
                VideoViewer(attachment: item.chatAttachment, loader: loader, startTime: 0, forceRefresh: false)
            }
        #endif
    }

    private var closeRow: some View {
        HStack {
            Spacer(minLength: 0)
            Button {
                dismiss()
            } label: {
                MaxIcon.close.view(size: MaxIcon.renderedSize)
                    .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
            }
            .buttonStyle(MaxIconButtonStyle.quiet)
            .accessibilityLabel(Text(localized("Close", table: "Shared")))
            .accessibilityIdentifier("library-detail-close")
        }
        .padding(.top, 6)
    }

    private var preview: some View {
        Button {
            if item.isVideo {
                viewingVideo = true
            } else if item.kind == .media {
                viewingImage = true
            }
        } label: {
            ZStack {
                MaxTheme.ColorToken.surfaceMuted.color
                if let picture {
                    Image(decorative: picture, scale: 1)
                        .resizable()
                        .scaledToFill()
                } else {
                    VStack(spacing: 8) {
                        (item.isVideo ? MaxIcon.video : attachmentGlyph(item.attachmentKind))
                            .view(size: MaxIcon.renderedSize)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        if item.kind != .media {
                            MaxTheme.verbatim(item.name, style: .caption, color: .textSecondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .padding(.horizontal, 16)
                        }
                    }
                }
                if item.isVideo {
                    MaxIcon.play.view(size: 22)
                        .foregroundStyle(Color.white)
                        .frame(width: 56, height: 56)
                        .background(
                            Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity),
                            in: Circle()
                        )
                }
            }
            .aspectRatio(4 / 3, contentMode: .fit)
            .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
                    .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(item.kind != .media)
        .accessibilityLabel(Text(verbatim: item.name))
        .accessibilityIdentifier("library-detail-preview")
    }

    private var actions: some View {
        VStack(spacing: 10) {
            if let conversationID = item.conversationID {
                Button {
                    onOpenConversation(conversationID)
                    dismiss()
                } label: {
                    actionLabel(icon: .chat, title: localized("Go to chat", table: "Library"))
                }
                .buttonStyle(MaxPrimaryCapsuleStyle())
                .accessibilityIdentifier("library-detail-go-chat")
            }
            HStack(spacing: 10) {
                shareButton
                #if os(iOS)
                    if item.kind == .media {
                        saveButton
                    }
                #else
                    showInFinderButton
                #endif
            }
        }
        .padding(.top, 20)
    }

    private func actionLabel(icon: MaxIcon, title: LocalizedStringResource) -> some View {
        HStack(spacing: 8) {
            icon.view(size: 18)
            Text(title)
        }
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder
    private var shareButton: some View {
        #if os(macOS)
            if let shareURL {
                ShareLink(item: shareURL) {
                    actionLabel(icon: .share, title: localized("Share", table: "Chat"))
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                .accessibilityIdentifier("library-detail-share")
            } else {
                prepareShareButton
            }
        #else
            prepareShareButton
        #endif
    }

    private var prepareShareButton: some View {
        Button {
            Task { await share() }
        } label: {
            actionLabel(icon: .share, title: localized("Share", table: "Chat"))
        }
        .buttonStyle(MaxSecondaryCapsuleStyle())
        .disabled(isPreparing)
        .accessibilityIdentifier("library-detail-share")
    }

    #if os(iOS)
        private var saveButton: some View {
            Button {
                Task { await saveToPhotos() }
            } label: {
                actionLabel(icon: .download, title: localized("Save to Photos", table: "Chat"))
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .disabled(isPreparing || isSaving)
            .accessibilityIdentifier("library-detail-save-photos")
        }
    #else
        private var showInFinderButton: some View {
            Button {
                Task { await showInFinder() }
            } label: {
                actionLabel(icon: .externalLink, title: localized("Show in Finder", table: "Library"))
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .disabled(isPreparing)
            .accessibilityIdentifier("library-detail-show-finder")
        }
    #endif

    private func loadPreview() async {
        picture = nil
        if item.isVideo {
            picture = await loader.cachedVideoPoster(id: item.id)
        } else if item.kind == .media {
            picture = await loader.thumbnail(id: item.id, maxPixelSize: 1024)
        }
    }

    /// The item as a temp file under its safe name, fetched once
    /// for the detail's actions; nil with a caption on failure.
    private func preparedFile() async -> URL? {
        if let shareURL { return shareURL }
        guard !isPreparing else { return nil }
        isPreparing = true
        defer { isPreparing = false }
        do {
            let url: URL
            if item.isVideo {
                guard let lease = await loader.videoFile(id: item.id, name: item.name)
                else { throw LibraryDetailError.unavailable }
                videoLease = lease
                url = try linkAttachmentTempFile(source: lease.url, name: item.name, kind: item.attachmentKind)
            } else {
                guard let data = await loader.bytes(id: item.id)
                else { throw LibraryDetailError.unavailable }
                url = try writeAttachmentTempFile(data: data, name: item.name, kind: item.attachmentKind)
            }
            shareURL = url
            return url
        } catch {
            showCaption(String(localized: "Could not load this item. Try again.", table: "Library", bundle: .module))
            return nil
        }
    }

    private func share() async {
        guard await preparedFile() != nil else { return }
        #if os(iOS)
            isSharing = true
        #endif
        // On the Mac the prepared file turns this button into the
        // share link above; the next tap shares it.
    }

    #if os(iOS)
        /// Add-only photo library access, as the media viewer saves.
        private func saveToPhotos() async {
            guard let url = await preparedFile(), !isSaving else { return }
            isSaving = true
            defer { isSaving = false }
            let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
            guard status == .authorized || status == .limited else {
                showCaption(saveFailureText)
                return
            }
            let photo = item.isVideo ? nil : (try? Data(contentsOf: url)).flatMap(UIImage.init(data:))
            guard item.isVideo || photo != nil else {
                showCaption(saveFailureText)
                return
            }
            do {
                try await PHPhotoLibrary.shared().performChanges {
                    if item.isVideo {
                        PHAssetChangeRequest.creationRequestForAssetFromVideo(atFileURL: url)
                    } else if let photo {
                        PHAssetChangeRequest.creationRequestForAsset(from: photo)
                    }
                }
                showCaption(String(localized: "Saved to Photos", table: "Chat", bundle: .module))
            } catch {
                showCaption(saveFailureText)
            }
        }

        private var saveFailureText: String {
            String(localized: "Could not save it. Try again.", table: "Library", bundle: .module)
        }
    #else
        private func showInFinder() async {
            guard let url = await preparedFile() else { return }
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    #endif

    private func showCaption(_ text: String) {
        caption = text
        AccessibilityNotification.Announcement(text).post()
    }
}

private enum LibraryDetailError: Error {
    case unavailable
}

#if os(iOS)
    /// The share sheet for the prepared file; the detail owns the
    /// temp file and deletes it when it goes.
    private struct LibraryShareSheet: UIViewControllerRepresentable {
        let url: URL

        func makeUIViewController(context: Context) -> UIActivityViewController {
            UIActivityViewController(activityItems: [url], applicationActivities: nil)
        }

        func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
    }
#endif
