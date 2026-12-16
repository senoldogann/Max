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

/// One library item's detail (task 863): preview, name, caption
/// facts, and the actions — Go to chat, Share, and Save to Photos
/// (iPhone media) or Show in Finder (Mac). The preview opens the
/// viewer. The iPhone fetches the file on the action; the Mac
/// prepares it on open, where the engine is local.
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
    @State private var previewLoaded = false
    /// True once the detail itself is gone (late preparations
    /// then clean up instead of leaking).
    @State private var isGone = false
    #if os(iOS)
        @State private var isSharing = false
    #else
        @State private var shareAnchor: NSView?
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
            .task(id: loader.isAvailable) {
                if loader.isAvailable { _ = await preparedFile(quiet: true) }
            }
        #endif
        .onDisappear {
            // Presenting the viewer or the share sheet also fires
            // this; only a real close cleans up.
            #if os(iOS)
                guard !viewingImage, !viewingVideo, !isSharing else { return }
            #else
                guard !viewingImage, !viewingVideo else { return }
            #endif
            isGone = true
            if let shareURL { removeAttachmentTempFile(shareURL) }
            videoLease?.release()
        }
        .onChange(of: viewingVideo) { _, viewing in
            if !viewing { Task { await loadPreview() } }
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

    @ViewBuilder
    private var preview: some View {
        if item.kind == .media {
            Button {
                if item.isVideo {
                    viewingVideo = true
                } else {
                    viewingImage = true
                }
            } label: {
                previewContent
            }
            .buttonStyle(.plain)
            .maxPointerCursor()
            .accessibilityLabel(Text(verbatim: item.name))
            .accessibilityIdentifier("library-detail-preview")
        } else {
            previewContent
                .accessibilityHidden(true)
        }
    }

    private var previewContent: some View {
        ZStack {
            MaxTheme.ColorToken.surfaceMuted.color
            if let picture {
                Image(decorative: picture, scale: 1)
                    .resizable()
                    .scaledToFill()
            } else if item.kind == .media, !previewLoaded {
                ProgressView()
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
                    .background(Color.black.opacity(MaxTheme.Shadow.pictureControlOpacity), in: Circle())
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

    private func actionLabel(icon: MaxIcon, title: LocalizedStringResource, isRunning: Bool = false) -> some View {
        HStack(spacing: 8) {
            if isRunning {
                ProgressView()
                    .controlSize(.small)
            } else {
                icon.view(size: 18)
            }
            Text(title)
        }
        .frame(maxWidth: .infinity)
    }

    private var shareButton: some View {
        Button {
            Task { await share() }
        } label: {
            actionLabel(icon: .share, title: localized("Share", table: "Chat"), isRunning: isPreparing)
        }
        .buttonStyle(MaxSecondaryCapsuleStyle())
        .disabled(isPreparing)
        .accessibilityIdentifier("library-detail-share")
        #if os(macOS)
            .background { LibraryShareAnchor { shareAnchor = $0 } }
        #endif
    }

    #if os(iOS)
        private var saveButton: some View {
            Button {
                Task { await saveToPhotos() }
            } label: {
                actionLabel(icon: .download, title: localized("Save to Photos", table: "Chat"), isRunning: isPreparing || isSaving)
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
                actionLabel(icon: .externalLink, title: localized("Show in Finder", table: "Shared"), isRunning: isPreparing)
            }
            .buttonStyle(MaxSecondaryCapsuleStyle())
            .disabled(isPreparing)
            .accessibilityIdentifier("library-detail-show-finder")
        }
    #endif

    private func loadPreview() async {
        if item.isVideo {
            picture = await loader.cachedVideoPoster(id: item.id)
        } else if item.kind == .media {
            picture = await loader.thumbnail(id: item.id, maxPixelSize: 1024)
        }
        previewLoaded = true
    }

    /// The item as a temp file under its safe name, fetched once
    /// for the actions; nil with a caption on failure (quietly for
    /// the Mac's on-open preparation). Finishing after the detail
    /// closed cleans up instead of leaking the file or lease.
    private func preparedFile(quiet: Bool = false) async -> URL? {
        if let shareURL, FileManager.default.fileExists(atPath: shareURL.path) {
            return shareURL
        }
        shareURL = nil
        videoLease?.release()
        videoLease = nil
        guard !isPreparing else { return nil }
        isPreparing = true
        defer { isPreparing = false }
        var lease: VideoFileLease?
        do {
            let url: URL
            if item.isVideo {
                guard let video = await loader.videoFile(id: item.id, name: item.name)
                else { throw LibraryDetailError.unavailable }
                lease = video
                url = try linkAttachmentTempFile(source: video.url, name: item.name, kind: item.attachmentKind)
            } else {
                guard let data = await loader.bytes(id: item.id)
                else { throw LibraryDetailError.unavailable }
                url = try writeAttachmentTempFile(data: data, name: item.name, kind: item.attachmentKind)
            }
            guard !Task.isCancelled, !isGone else {
                removeAttachmentTempFile(url)
                lease?.release()
                return nil
            }
            videoLease = lease
            shareURL = url
            return url
        } catch {
            lease?.release()
            if !quiet, !Task.isCancelled, !isGone {
                showCaption(String(localized: "Could not load this item. Try again.", table: "Library", bundle: .module))
            }
            return nil
        }
    }

    private func share() async {
        guard let url = await preparedFile(), !isGone else { return }
        #if os(iOS)
            isSharing = true
        #else
            guard let shareAnchor else { return }
            NSSharingServicePicker(items: [url])
                .show(relativeTo: shareAnchor.bounds, of: shareAnchor, preferredEdge: .minY)
        #endif
    }

    #if os(iOS)
        private func saveToPhotos() async {
            guard let url = await preparedFile(), !isSaving, !isGone else { return }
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
            let isVideo = item.isVideo
            do {
                try await PHPhotoLibrary.shared().performChanges {
                    if isVideo {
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
            guard let url = await preparedFile(), !isGone else { return }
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

#if os(macOS)
    private struct LibraryShareAnchor: NSViewRepresentable {
        let onMake: (NSView) -> Void

        func makeNSView(context: Context) -> NSView {
            let view = NSView()
            onMake(view)
            return view
        }

        func updateNSView(_ view: NSView, context: Context) {}
    }
#endif

#if os(iOS)
    /// The share sheet; the detail owns and deletes the temp file.
    private struct LibraryShareSheet: UIViewControllerRepresentable {
        let url: URL

        func makeUIViewController(context: Context) -> UIActivityViewController {
            UIActivityViewController(activityItems: [url], applicationActivities: nil)
        }

        func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
    }
#endif
